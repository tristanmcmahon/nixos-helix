#!/usr/bin/env bash
# Promote reviewed origin/main without requiring the user's active checkout to
# be clean. Git worktree plumbing is intentionally distinct from NixOS activation.
#
# Outcome contract (recorded in the deployment journal below): every
# --execute run ends in exactly one of four outcomes --
#   verified_success         candidate is running, selected and healthy.
#   rejected_before_mutation stopped by validation before any system
#                             mutation; nothing to recover.
#   verified_rollback        activation failed or was unhealthy; the
#                             previous generation was restored and
#                             independently confirmed running and healthy.
#   recovery_required        the outcome is uncertain (rollback could not
#                             be verified, or activation succeeded but the
#                             effective boot default is ambiguous). Always
#                             stops; never loops or retries on its own.
# --check performs no mutation and does not touch the journal.
#
# The functions below this comment and above main() are pure and
# parameterised so scripts/test-helix-deploy-safety.sh can exercise them
# directly, with mocked commands on PATH, without a real git remote, build
# or activation. main() runs only when this file is executed, not sourced.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: helix-deploy-isolated --check|--execute

--check    fetch reviewed origin/main into a temporary clean worktree and
           run the quick validation gate, without a NixOS activation
--execute  additionally build/diff/test-activate/health-check and switch,
           with an attempted, verified rollback on any failed or unhealthy
           activation step

Does not stash, reset, checkout, commit, clean or modify the active worktree.
EOF
}

# Fixed, conservative floors rather than a figure computed from this build:
# 8 GiB on root/store reuses the exact floor scripts/reinstall/preflight.sh
# already treats as unsafe for a build, instead of maintaining two numbers;
# 1 GiB on home generously covers the small home-generated-configuration
# writers Helix owns (a few kilobytes each); 256 MiB on the ESP covers one
# more kernel+initrd pair alongside configurationLimit=2 (system/boot.nix).
# Inode floors are far below a healthy ext4's free-inode count but catch
# real exhaustion; FAT32 (the ESP) has no inode accounting, so a reported
# itotal of 0 there skips the inode check rather than failing it.
check_capacity() {
  local path=$1 min_bytes=$2 min_inodes=$3 label=$4
  local avail_bytes total_inodes avail_inodes
  avail_bytes=$(df --output=avail -B1 "$path" 2>/dev/null | tail -n1 | tr -d ' ') || true
  if [[ -z $avail_bytes || ! $avail_bytes =~ ^[0-9]+$ ]]; then
    printf 'Refusing activation: could not measure free space on %s (%s).\n' "$label" "$path" >&2
    return 1
  fi
  if ((avail_bytes < min_bytes)); then
    printf 'Refusing activation: %s has %s bytes free, below the %s byte floor.\n' \
      "$label" "$avail_bytes" "$min_bytes" >&2
    return 1
  fi
  ((min_inodes > 0)) || return 0
  total_inodes=$(df --output=itotal "$path" 2>/dev/null | tail -n1 | tr -d ' ') || true
  if [[ -z $total_inodes || ! $total_inodes =~ ^[0-9]+$ ]]; then
    printf 'Refusing activation: could not measure inode capacity on %s (%s).\n' "$label" "$path" >&2
    return 1
  fi
  ((total_inodes > 0)) || return 0
  avail_inodes=$(df --output=iavail "$path" 2>/dev/null | tail -n1 | tr -d ' ') || true
  if [[ -z $avail_inodes || ! $avail_inodes =~ ^[0-9]+$ ]]; then
    printf 'Refusing activation: could not measure free inodes on %s (%s).\n' "$label" "$path" >&2
    return 1
  fi
  if ((avail_inodes < min_inodes)); then
    printf 'Refusing activation: %s has %s free inodes, below the %s floor.\n' \
      "$label" "$avail_inodes" "$min_inodes" >&2
    return 1
  fi
}
preflight_capacity() {
  local home_target root_target
  home_target=$(df --output=target "$HOME" 2>/dev/null | tail -n1 | tr -d ' ')
  root_target=$(df --output=target / 2>/dev/null | tail -n1 | tr -d ' ')
  check_capacity / 8589934592 10000 'root' || return 1
  check_capacity /nix/store 8589934592 10000 'the Nix store' || return 1
  if [[ -n $home_target && $home_target != "$root_target" ]]; then
    check_capacity "$HOME" 1073741824 10000 'home' || return 1
  fi
  check_capacity /boot 268435456 0 'the ESP' || return 1
}

# A non-rollback-triggering, candidate-specific check: by the time this
# runs, the running system is already confirmed correct and healthy, so an
# ambiguous boot default does not warrant discarding a good switch. It is
# its own attended finding instead -- see docs/boot-menu.md's
# default-selection collision, reproduced there against the real builder.
check_effective_default() {
  local candidate=$1
  local block options
  block=$(sudo -n bootctl status 2>/dev/null) || {
    printf 'Could not query bootctl status to verify the effective boot default.\n' >&2
    return 1
  }
  options=$(printf '%s\n' "$block" |
    awk '/^Default Boot Loader Entry:/{f=1} f && /^ *options:/{print; exit}')
  if [[ $options != *"init=$candidate/init"* ]]; then
    printf 'WARNING: the effective default boot entry does not reference this deployment'\''s own closure.\n' >&2
    printf '%s\n' "$options" >&2
    printf 'This matches the documented default-selection collision in docs/boot-menu.md\n' >&2
    printf '(a closure shared with a named profile) or a stale EFI override. The running\n' >&2
    printf 'system itself is confirmed healthy; only the boot pointer needs attention.\n' >&2
    printf 'Attended check and fix, never automatic:\n' >&2
    printf '  sudo bootctl status | grep -A6 "Default Boot Loader Entry"\n' >&2
    printf '  sudo bootctl list | grep -B1 -A6 nixos\n' >&2
    printf '  sudo bootctl set-default <this generation'"'"'s own content-hash entry>.conf\n' >&2
    return 1
  fi
}

# A small, append-only, private journal: one line per terminal outcome,
# never containing secrets. Its purpose is discoverability, not automation
# -- a run killed outright (SIGKILL, power loss) leaves no terminal line at
# all; the next invocation refuses to start until a human has looked and
# archived it. Nothing here ever reads the journal to decide what to do.
journal_write() {
  local file=$1 commit=$2 candidate=$3 previous=$4 previous_profile=$5 phase=$6 result=$7
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$(date --iso-8601=seconds)" "$commit" "$candidate" "$previous" "$previous_profile" \
    "$phase" "$result" >> "$file"
}
journal_last_outcome() {
  local file=$1
  [[ -s $file ]] || return 0
  tail -n1 -- "$file" | cut -f7
}
# Safe-to-proceed outcomes: either nothing happened, or the system is
# independently confirmed in a known-good state. Anything else -- including
# an unresolved recovery_required, or a dangling non-terminal line left by a
# run that never reached its own exit trap -- blocks a new run.
journal_is_resolved() {
  case $1 in
    # An empty outcome means no journal entry exists yet (the first run
    # ever, or one that already fully rotated); that is not unresolved.
    ""|verified_success|verified_rollback|rejected_before_mutation) return 0 ;;
    *) return 1 ;;
  esac
}

# Issues the rollback, then verifies each step independently rather than
# trusting the commands' own exit status -- expired sudo credentials or a
# partial switch must stop here, never loop or retry. Each failure mode
# prints its own specific attended recovery commands.
verified_rollback_restore() {
  local previous=$1 previous_profile=$2
  printf '\nDeployment failed; attempting restoration of the prior boot profile and runtime.\n' >&2
  if ! sudo -n nix-env --profile /nix/var/nix/profiles/system --set "$previous_profile"; then
    printf 'CRITICAL: rollback could not be verified: could not restore the previous system profile. Use the boot menu, or:\n' >&2
    printf '  sudo nix-env --profile /nix/var/nix/profiles/system --set %s\n' "$previous_profile" >&2
    printf '  sudo %s/bin/switch-to-configuration switch\n' "$previous" >&2
    return 1
  fi
  if ! sudo -n "$previous/bin/switch-to-configuration" switch; then
    printf 'CRITICAL: rollback could not be verified: the previous profile is selected but switch-to-configuration failed. Use the boot menu, or:\n' >&2
    printf '  sudo %s/bin/switch-to-configuration switch\n' "$previous" >&2
    return 1
  fi
  local selected running
  selected=$(readlink -e /nix/var/nix/profiles/system 2>/dev/null || true)
  running=$(readlink -e /run/current-system 2>/dev/null || true)
  if [[ $selected != "$previous" || $running != "$previous" ]]; then
    printf 'CRITICAL: rollback could not be verified: selected or running system does not match the previous closure.\n' >&2
    printf 'selected: %s\nrunning: %s\nexpected: %s\n' "${selected:-unknown}" "${running:-unknown}" "$previous" >&2
    printf 'Use the boot menu, or:\n' >&2
    printf '  sudo nix-env --profile /nix/var/nix/profiles/system --set %s\n' "$previous_profile" >&2
    printf '  sudo %s/bin/switch-to-configuration switch\n' "$previous" >&2
    return 1
  fi
  if ! "$previous/sw/bin/helix-health" --check >/dev/null 2>&1; then
    printf 'CRITICAL: rollback could not be verified: the previous generation is running and selected but unhealthy. Use the boot menu, or:\n' >&2
    printf '  sudo bootctl status ; helix-health --check\n' >&2
    return 1
  fi
  printf 'Rollback verified: running system restored to %s.\n' "$previous" >&2
  return 0
}

main() {
  case ${1:-} in
    --check|--execute)
      [[ $# -eq 1 ]] || { usage >&2; exit 2; }
      mode=$1
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      usage >&2
      exit 2
      ;;
  esac

  source_checkout=${helix_checkout:-"$HOME/Projects/nixos-helix"}
  [[ -d $source_checkout/.git || -f $source_checkout/.git ]] || {
    printf 'Missing canonical Git checkout: %s\n' "$source_checkout" >&2
    exit 1
  }
  source_checkout=$(cd -- "$source_checkout" && pwd -P)
  git_safe() {
    git -c core.fsmonitor=false -c core.hooksPath=/dev/null -C "$source_checkout" "$@"
  }

  remote=$(git_safe remote get-url origin)
  case "$remote" in
    https://github.com/tristanmcmahon/nixos-helix|\
    https://github.com/tristanmcmahon/nixos-helix.git|\
    git@github.com:tristanmcmahon/nixos-helix.git|\
    ssh://git@github.com/tristanmcmahon/nixos-helix.git)
      ;;
    *)
      printf 'Refusing unexpected source origin: %s\n' "$remote" >&2
      exit 1
      ;;
  esac

  state_root="$HOME/.local/state/helix/isolated-deploy"
  install -d -m 0700 -- "$state_root"
  exec 9>"$state_root/deploy.lock"
  if ! flock -n 9; then
    printf 'Another isolated Helix deployment is running.\n' >&2
    exit 1
  fi

  journal_file="$state_root/journal"
  commit=""
  candidate=""
  previous=""
  previous_profile=""
  outcome=""
  # --check never mutates anything, so it neither reads nor writes the
  # journal: only an --execute transaction needs to be discoverable.
  if [[ $mode == --execute ]] && ! journal_is_resolved "$(journal_last_outcome "$journal_file")"; then
    printf 'Refusing to start: the previous deployment journal entry was never resolved.\n' >&2
    printf 'Inspect the actual system before doing anything else:\n' >&2
    printf '  readlink -e /run/current-system /nix/var/nix/profiles/system\n' >&2
    printf '  sudo bootctl status | grep -A6 "Default Boot Loader Entry"\n' >&2
    printf '  helix-health --check\n' >&2
    printf 'Once reviewed, archive the journal to acknowledge it and continue:\n' >&2
    printf '  mv %s %s.reviewed.%s\n' "$journal_file" "$journal_file" "$(date +%s)" >&2
    exit 1
  fi

  scratch=
  staged=
  registered=0
  rollback_needed=0
  on_exit() {
    local code=$?
    trap - EXIT INT TERM
    if [[ $mode == --execute ]]; then
      if [[ -z $outcome ]]; then
        if ((rollback_needed && code != 0)); then
          if verified_rollback_restore "$previous" "$previous_profile"; then
            outcome=verified_rollback
          else
            outcome=recovery_required
          fi
        elif ((code != 0)); then
          outcome=rejected_before_mutation
        else
          outcome=verified_success
        fi
      fi
      # Best-effort: a journal write that fails (e.g. the exact disk
      # exhaustion this PR hardens against) must not stop the worktree and
      # scratch-directory cleanup below.
      journal_write "$journal_file" "$commit" "$candidate" "$previous" "$previous_profile" exit "$outcome" || true
    fi
    cd -- "$source_checkout" || true
    if ((registered)); then
      if ! git_safe worktree remove -- "$staged"; then
        printf 'Temporary Git worktree retained for inspection: %s\n' "$staged" >&2
        exit "$code"
      fi
    fi
    if [[ -n $scratch ]]; then
      rm -f -- "$scratch/system"
      rmdir -- "$scratch" 2>/dev/null || true
    fi
    exit "$code"
  }
  trap on_exit EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  printf 'Fetching reviewed main (active checkout state is not inspected or changed)...\n'
  git_safe fetch --no-tags origin refs/heads/main:refs/remotes/origin/main
  commit=$(git_safe rev-parse --verify 'refs/remotes/origin/main^{commit}')
  printf 'Reviewed candidate: %s\n' "$commit"

  scratch=$(mktemp -d "$state_root/stage.XXXXXXXX")
  staged="$scratch/repo"
  git_safe worktree add --detach -- "$staged" "$commit"
  registered=1

  cd -- "$staged"
  if [[ -n $(git -c core.fsmonitor=false -c core.hooksPath=/dev/null status --porcelain) ]]; then
    printf 'Refusing unexpectedly dirty deployment worktree.\n' >&2
    exit 1
  fi
  # shellcheck source=/dev/null
  source "$staged/scripts/release-environment.sh"
  printf 'Validating reviewed candidate %s in its pinned development shell...\n' "$commit"
  ./scripts/dev-shell.sh --run './scripts/check.sh --quick'

  if [[ $mode == --check ]]; then
    printf 'Isolated candidate validation passed. No NixOS activation performed.\n'
    exit 0
  fi

  printf 'Checking storage capacity before building...\n'
  preflight_capacity

  printf 'Building production candidate from isolated worktree...\n'
  if command -v nom >/dev/null 2>&1; then
    nix-build --out-link "$scratch/system" '<nixpkgs/nixos>' -A system 2>&1 | nom
  else
    nix-build --out-link "$scratch/system" '<nixpkgs/nixos>' -A system
  fi
  candidate=$(readlink -e "$scratch/system")
  [[ -x $candidate/bin/switch-to-configuration && -x $candidate/sw/bin/helix-health ]] || {
    printf 'Candidate is missing its activation or runtime-health tool.\n' >&2
    exit 1
  }
  printf 'Package and closure differences:\n'
  nvd diff /run/current-system "$candidate"

  previous=$(readlink -e /run/current-system)
  previous_profile=$(readlink -e /nix/var/nix/profiles/system)
  if [[ $previous != "$previous_profile" ]]; then
    printf 'Refusing activation: currently running and selected boot generations differ.\n' >&2
    printf 'running: %s\nselected: %s\n' "$previous" "$previous_profile" >&2
    exit 1
  fi
  [[ -x $previous/bin/switch-to-configuration && -x $previous/sw/bin/helix-health ]] || {
    printf 'Refusing activation: previous generation has no safe recovery commands.\n' >&2
    exit 1
  }
  printf 'Checking the running known-good system before promotion...\n'
  "$previous/sw/bin/helix-health" --check

  sudo -v
  fallback_root=/nix/var/nix/gcroots/helix-known-good
  fallback_tmp="$fallback_root.new.$$"
  sudo -n install -d -m 0755 /nix/var/nix/gcroots
  sudo -n ln -s -- "$previous" "$fallback_tmp"
  if ! sudo -n mv -Tf -- "$fallback_tmp" "$fallback_root"; then
    sudo -n rm -f -- "$fallback_tmp" || true
    printf 'Refusing activation without a protected known-good store closure.\n' >&2
    exit 1
  fi

  printf 'Checking storage capacity again before activating...\n'
  preflight_capacity

  rollback_needed=1
  # Written before the first mutating activation step, not just at exit: if
  # this process is killed outright (SIGKILL, power loss) the EXIT trap
  # never runs and no "exit" line follows, so this is the last line the next
  # invocation sees -- correctly refusing to start until a human looks.
  journal_write "$journal_file" "$commit" "$candidate" "$previous" "$previous_profile" switch started
  printf 'Test-activating isolated candidate...\n'
  sudo -n "$candidate/bin/switch-to-configuration" test
  printf 'Checking candidate runtime health...\n'
  "$candidate/sw/bin/helix-health" --check
  printf 'Registering candidate as a system generation...\n'
  sudo -n nix-env --profile /nix/var/nix/profiles/system --set "$candidate"
  printf 'Selecting candidate as boot generation...\n'
  sudo -n "$candidate/bin/switch-to-configuration" switch

  printf 'Verifying the switch actually took effect...\n'
  current=$(readlink -e /run/current-system)
  selected=$(readlink -e /nix/var/nix/profiles/system)
  if [[ $current != "$candidate" || $selected != "$candidate" ]]; then
    printf 'CRITICAL: switch-to-configuration reported success but running or selected is not the candidate.\n' >&2
    printf 'running: %s\nselected: %s\nexpected: %s\n' "$current" "$selected" "$candidate" >&2
    exit 1
  fi
  printf 'Re-checking runtime health on the now-current system...\n'
  if ! "$candidate/sw/bin/helix-health" --check; then
    printf 'CRITICAL: the switch completed but runtime health fails on the now-current system (a false-green activation).\n' >&2
    exit 1
  fi
  # Running system is now confirmed correct and healthy; rolling back from
  # here on would discard a good switch rather than recover from a bad one.
  rollback_needed=0

  if ! check_effective_default "$candidate"; then
    outcome=recovery_required
    exit 1
  fi

  outcome=verified_success
  printf 'Successful isolated deployment: %s\n' "$commit"
  printf 'Current system: %s\n' "$(readlink -f /nix/var/nix/profiles/system)"
  printf 'Protected previous generation: %s\n' "$previous"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
