#!/usr/bin/env bash
# Promote reviewed origin/main without requiring the user's active checkout to
# be clean. Git worktree plumbing is intentionally distinct from NixOS activation.
#
# Outcome contract (recorded in the deployment journal below): every
# --execute run ends in exactly one of four outcomes --
#   verified_success         candidate is running, selected and healthy,
#                             the effective boot default independently
#                             confirms it with no stale/persistent EFI
#                             override, golden recovery readiness is
#                             independently confirmed, and the Helix-owned
#                             generated-configuration writers it depends on
#                             actually produced their expected effect.
#   rejected_before_mutation stopped by validation before any system
#                             mutation; nothing to recover.
#   verified_rollback         activation failed or was unhealthy; the
#                             previous generation was restored and
#                             independently confirmed running, selected,
#                             healthy, correctly boot-selected, with golden
#                             recovery readiness intact and its own
#                             consequential configuration verified.
#   recovery_required         the outcome is uncertain: rollback could not
#                             be fully verified, or mutation began and
#                             something failed afterward with rollback no
#                             longer appropriate. Always stops; never loops
#                             or retries on its own.
# --check performs no mutation and does not touch the journal.
#
# Whether production mutation has begun is tracked by its own variable
# (mutation_began), independently of rollback_needed, which legitimately
# gets cleared once a good switch makes rolling back inappropriate. This
# means on_exit's own structure, not a remembered special case at each call
# site, guarantees that no failure after mutation begins can be reported as
# rejected_before_mutation.
#
# The functions below this comment and above main() are pure and
# parameterised so scripts/test-helix-deploy-safety.sh can exercise them
# directly, with mocked commands on PATH, without a real git remote, build
# or activation. scripts/test-helix-deploy-integration.sh additionally
# drives main() itself, with its own exit traps, inside a fully mocked,
# isolated environment. main() runs only when this file is executed, not
# sourced.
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
# 8 GiB on root/store/build-tmp reuses the exact floor
# scripts/reinstall/preflight.sh already treats as unsafe for a build,
# instead of maintaining several different numbers; 1 GiB on home
# generously covers the small home-generated-configuration writers Helix
# owns (a few kilobytes each); 256 MiB on the ESP covers one more
# kernel+initrd pair alongside configurationLimit=2 (system/boot.nix).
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
mount_target() {
  df --output=target "$1" 2>/dev/null | tail -n1 | tr -d ' '
}
preflight_capacity() {
  local home_target root_target boot_target build_tmp build_tmp_target
  root_target=$(mount_target /) || true
  if [[ -z $root_target ]]; then
    printf 'Refusing activation: could not determine the mount identity of /.\n' >&2
    return 1
  fi
  check_capacity / 8589934592 10000 'root' || return 1
  check_capacity /nix/store 8589934592 10000 'the Nix store' || return 1

  home_target=$(mount_target "$HOME") || true
  if [[ -z $home_target ]]; then
    printf 'Refusing activation: could not determine the mount identity of %s.\n' "$HOME" >&2
    return 1
  fi
  if [[ $home_target != "$root_target" ]]; then
    check_capacity "$HOME" 1073741824 10000 'home' || return 1
  fi

  # The actual Nix builder's filesystem, not this shell's own TMPDIR: a
  # sandboxed build on a daemon-based, multi-user Nix install (the normal
  # NixOS configuration) runs under the daemon's own build-dir default,
  # /nix/var/nix/builds -- not under the calling script's TMPDIR, which
  # the daemon never inherits or consults. Checking $HOME/.cache or a
  # bare /tmp here would silently measure the wrong filesystem. /nix/var/nix
  # (rather than the builds/ subdirectory, which may not exist yet) is
  # checked directly since it is guaranteed to exist and share the same
  # mount as wherever a build sandbox would actually be created.
  build_tmp=/nix/var/nix
  build_tmp_target=$(mount_target "$build_tmp") || true
  if [[ -z $build_tmp_target ]]; then
    printf 'Refusing activation: could not determine the mount identity of %s.\n' "$build_tmp" >&2
    return 1
  fi
  if [[ $build_tmp_target != "$root_target" ]]; then
    check_capacity "$build_tmp" 8589934592 10000 'the Nix builder filesystem' || return 1
  fi

  # The ESP must actually be its own mount, not silently measuring the root
  # filesystem's free space because /boot isn't mounted -- a false sense of
  # safety is worse than an explicit refusal.
  boot_target=$(mount_target /boot) || true
  if [[ -z $boot_target ]]; then
    printf 'Refusing activation: could not determine the mount identity of /boot.\n' >&2
    return 1
  fi
  if [[ $boot_target == "$root_target" ]]; then
    printf 'Refusing activation: /boot is not an independently mounted filesystem (the ESP may not be mounted).\n' >&2
    return 1
  fi
  check_capacity /boot 268435456 0 'the ESP' || return 1
}

# Independently verifies boot selection at three levels, since a persistent
# EFI override takes priority over loader.conf (loader.conf(5)) and can
# silently survive a later change -- exactly the documented incident in
# docs/boot-menu.md: (1) loader.conf's own declared default, read directly
# rather than inferred from bootctl's interpretation of it; (2) the
# EFI-effective default bootctl actually reports, which an override can
# make disagree with (1); (3) whether a persistent override exists at all
# in efivarfs, even one that currently happens to agree with (1) and (2) --
# it is a forward-looking hazard either way, since per loader.conf(5) it
# "does not expire" and will silently outlive this deployment. A
# non-rollback-triggering, candidate-specific check: by the time this runs
# in the success path, the running system is already confirmed correct and
# healthy, so a boot-selection finding does not warrant discarding a good
# switch. It is its own attended finding instead, never auto-corrected.
check_boot_selection() {
  local candidate=$1
  local loader_conf default_id entry_block entry_title entry_options
  local status_block effective_source effective_id
  local efi_default_override efi_default_status efi_oneshot_override efi_oneshot_status

  loader_conf=$(sudo -n cat /boot/loader/loader.conf 2>/dev/null) || {
    printf 'Could not read /boot/loader/loader.conf to verify the boot default.\n' >&2
    return 1
  }
  default_id=$(awk '$1 == "default" { print $2; exit }' <<<"$loader_conf")
  if [[ -z $default_id ]]; then
    printf 'loader.conf declares no default entry.\n' >&2
    return 1
  fi
  entry_block=$(sudo -n cat "/boot/loader/entries/$default_id" 2>/dev/null) || {
    printf "Could not read loader.conf's own default entry: %s\n" "$default_id" >&2
    return 1
  }
  entry_title=$(awk '$1 == "title" { $1 = ""; print; exit }' <<<"$entry_block")
  entry_options=$(awk '$1 == "options" { $1 = ""; print; exit }' <<<"$entry_block")
  # The actual generation-84 incident: production and a named profile can
  # reference the *identical* closure, so checking init= alone is not
  # enough -- loader.conf resolved to the named profile's own bracketed
  # title ("NixOS [helix-candidate-2611]"), not production's plain "NixOS"
  # entry, even though both pointed at the same init. Reproduced exactly in
  # scripts/test-helix-deploy-safety.sh against this same function.
  if [[ $entry_title == *\[*\]* ]]; then
    printf "WARNING: loader.conf's own default entry (%s) is a named-profile entry (title:%s),\n" \
      "$default_id" "$entry_title" >&2
    printf "not production's own plain entry, even if it happens to reference the same closure.\n" >&2
    printf 'This matches the documented default-selection collision in docs/boot-menu.md\n' >&2
    printf '(a closure shared with a named profile).\n' >&2
    printf 'Attended check and fix, never automatic:\n' >&2
    printf '  sudo bootctl list | grep -B1 -A6 nixos\n' >&2
    printf '  sudo bootctl set-default <this generation'"'"'s own content-hash entry>.conf\n' >&2
    return 1
  fi
  if [[ $entry_options != *"init=$candidate/init"* ]]; then
    printf "WARNING: loader.conf's own default entry (%s) does not reference this deployment's own closure.\n" \
      "$default_id" >&2
    printf 'options:%s\n' "$entry_options" >&2
    printf 'This matches the documented default-selection collision in docs/boot-menu.md\n' >&2
    printf '(a closure shared with a named profile).\n' >&2
    printf 'Attended check and fix, never automatic:\n' >&2
    printf '  sudo bootctl list | grep -B1 -A6 nixos\n' >&2
    printf '  sudo bootctl set-default <this generation'"'"'s own content-hash entry>.conf\n' >&2
    return 1
  fi

  status_block=$(sudo -n bootctl status 2>/dev/null) || {
    printf 'Could not query bootctl status to verify the effective boot default.\n' >&2
    return 1
  }
  # Compare entry identity, not merely closure: two different entries can
  # share the same init= (the actual generation-84 shape, reproduced
  # above for loader.conf itself), so confirming the EFI-effective entry
  # really is loader.conf's own declared default -- by ID, via the
  # "source:" field's own filename, not by whether its closure happens to
  # match -- is the only check that cannot be fooled by that shape.
  effective_source=$(awk '/^Default Boot Loader Entry:/{f=1} f && /^ *source:/{print; exit}' \
    <<<"$status_block")
  # bootctl appends a parenthetical note of which partition the entry was
  # found on (e.g. "... (on the EFI System Partition)"), confirmed
  # directly against the real physical host: it is not part of the entry
  # filename, but was being retained verbatim, which made effective_id
  # never equal default_id (loader.conf's own plain filename) even when
  # they genuinely agreed -- a false "stale EFI override" on every run.
  effective_id=${effective_source##*/}
  effective_id=${effective_id%% (*}
  if [[ -z $effective_id ]]; then
    printf 'Could not determine the EFI-effective default boot entry ID from bootctl status.\n' >&2
    return 1
  fi
  if [[ $effective_id != "$default_id" ]]; then
    printf "WARNING: the EFI-effective default boot entry (%s) is not loader.conf's own\n" "$effective_id" >&2
    printf "declared default entry (%s), by identity -- not merely by closure.\n" "$default_id" >&2
    printf "This is a stale EFI override (docs/boot-menu.md): the firmware's live selection\n" >&2
    printf 'disagrees with loader.conf.\n' >&2
    printf 'Attended check and fix, never automatic:\n' >&2
    printf '  sudo bootctl status | sed -n "/Default Boot Loader Entry:/,/^$/p"\n' >&2
    printf '  sudo bootctl set-default ""   # hand control back to loader.conf\n' >&2
    return 1
  fi

  # The authoritative signal for override presence is efivarfs itself, not
  # an inference from bootctl's prose -- both the persistent default and
  # the one-shot override (consumed by firmware after the next boot, but
  # still a sign the *next* physical boot may not follow loader.conf
  # either). A failed inspection (nonzero find, distinct from "ran fine
  # and found nothing") fails closed: it is never treated as "confirmed
  # absent."
  efi_default_override=$(sudo -n find /sys/firmware/efi/efivars -maxdepth 1 \
    -name 'LoaderEntryDefault-*' -print -quit 2>&1)
  efi_default_status=$?
  if ((efi_default_status != 0)); then
    printf 'Could not inspect efivarfs for a persistent EFI boot-default override: %s\n' \
      "$efi_default_override" >&2
    return 1
  fi
  efi_oneshot_override=$(sudo -n find /sys/firmware/efi/efivars -maxdepth 1 \
    -name 'LoaderEntryOneShot-*' -print -quit 2>&1)
  efi_oneshot_status=$?
  if ((efi_oneshot_status != 0)); then
    printf 'Could not inspect efivarfs for a one-shot EFI boot-default override: %s\n' \
      "$efi_oneshot_override" >&2
    return 1
  fi
  if [[ -n $efi_default_override ]]; then
    printf 'WARNING: a persistent EFI boot-default override is set (%s).\n' "$efi_default_override" >&2
    printf "It currently resolves to this deployment's own closure, but per loader.conf(5)\n" >&2
    printf "and docs/boot-menu.md it does not expire and will silently override every\n" >&2
    printf "future deployment's own loader.conf default until cleared.\n" >&2
    printf 'Attended fix, never automatic:\n' >&2
    printf '  sudo bootctl set-default ""\n' >&2
    return 1
  fi
  if [[ -n $efi_oneshot_override ]]; then
    printf 'WARNING: a one-shot EFI boot-default override is set (%s).\n' "$efi_oneshot_override" >&2
    printf 'It is consumed by firmware after the next boot, but its presence now means the\n' >&2
    printf "next physical boot may not follow loader.conf's own default either.\n" >&2
    printf 'Attended fix, never automatic:\n' >&2
    printf '  sudo bootctl set-oneshot ""\n' >&2
    return 1
  fi
}

# A deployment-acceptance check, deliberately separate from the
# NAS-independent runtime health gate (docs/survivability-contract.md: the
# runtime gate and recovery-readiness are different planes, and a degraded
# golden baseline must never gate ordinary boot or promotion). Golden being
# degraded does not mean the candidate or restored previous generation is
# itself unhealthy, so this is non-rollback-triggering, like
# check_boot_selection.
check_golden_recovery() {
  local system=$1
  if [[ ! -x "$system/sw/bin/helix-golden-recovery-status" ]]; then
    printf 'This generation has no golden-recovery reporting tool installed.\n' >&2
    return 1
  fi
  if ! sudo -n "$system/sw/bin/helix-golden-recovery-status" --verify-boot-entry; then
    printf 'Golden recovery readiness could not be independently verified.\n' >&2
    return 1
  fi
}

# A deployment-level check for the actual effect of Helix-owned
# generated-configuration writers, not folded into helix-health's
# general-purpose runtime gate (which deliberately does not enumerate every
# feature-specific oneshot writer -- see system/commands.nix's own
# criticalUserUnits list). Checks the writer's own recorded systemd Result
# (the correct signal for a oneshot unit, whose is-active state is
# "inactive" after a successful run, not "active") and the file it was
# actually supposed to produce, which is the stronger of the two: a unit
# can report success without the deployed content actually matching if
# something unexpected intervenes. Non-rollback-triggering, like the other
# post-switch attended findings: a stale terminal theme does not warrant
# discarding an otherwise-good switch.
# Paths default to the real locations; arguments exist so
# scripts/test-helix-deploy-safety.sh can point at disposable files instead.
check_consequential_configuration() {
  local ghostty_source=${1:-/etc/helix/ghostty/config.ghostty}
  local ghostty_destination=${2:-${XDG_CONFIG_HOME:-$HOME/.config}/ghostty/config.ghostty}
  local gitconfig=${3:-$HOME/.gitconfig}
  if ! systemctl --user show-environment >/dev/null 2>&1; then
    printf 'No user session is available; consequential configuration could not be checked.\n' >&2
    return 1
  fi
  local failed=0 result
  result=$(systemctl --user show -p Result --value helix-ghostty-config.service 2>/dev/null) || result=""
  if [[ $result != success ]]; then
    printf 'helix-ghostty-config.service did not report success (result: %s).\n' "${result:-unknown}" >&2
    failed=1
  elif ! cmp -s "$ghostty_source" "$ghostty_destination" 2>/dev/null; then
    printf 'The deployed Ghostty configuration does not match the generated source.\n' >&2
    failed=1
  fi
  result=$(systemctl --user show -p Result --value helix-git-credential-helper.service 2>/dev/null) || result=""
  if [[ $result != success ]]; then
    printf 'helix-git-credential-helper.service did not report success (result: %s).\n' "${result:-unknown}" >&2
    failed=1
  else
    local helper
    helper=$(git config --file "$gitconfig" --get-all \
      credential.https://github.com.helper 2>/dev/null | tail -n1) || helper=""
    if [[ $helper != '!gh auth git-credential' ]]; then
      printf 'The GitHub credential helper is not configured as expected (found: %s).\n' "${helper:-none}" >&2
      failed=1
    fi
  fi
  ((failed == 0))
}

# A small, append-only, private journal: one line per terminal outcome,
# never containing secrets. Its purpose is discoverability, not automation
# -- nothing here ever reads the journal to decide what to do next.
journal_write() {
  local file=$1 commit=$2 candidate=$3 previous=$4 previous_profile=$5 phase=$6 result=$7
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$(date --iso-8601=seconds)" "$commit" "$candidate" "$previous" "$previous_profile" \
    "$phase" "$result" >> "$file" || return 1
  # fsync the file so a line that matters for crash discoverability is not
  # left sitting in a page-cache buffer. A failure here is propagated, not
  # swallowed: an outcome that could not be durably recorded must never be
  # treated as verified by the caller, the same way a failed append above
  # is not. This still cannot guarantee survival of a genuine power loss on
  # storage whose own write cache lacks power-loss protection -- a residual
  # risk documented in docs/deployment-integrity-167.md, not assumed away.
  sync -- "$file" || return 1
}
# Distinguishes a genuinely absent journal (fine -- nothing has ever run,
# or the owner archived it) from one that exists but is unreadable, empty
# or malformed (all treated as unsafe to proceed past: each could itself be
# the symptom of an interrupted or partially written record).
journal_last_outcome() {
  local file=$1
  [[ -e $file ]] || { printf ''; return 0; }
  [[ -r $file ]] || { printf 'unreadable'; return 0; }
  local last_line
  last_line=$(tail -n1 -- "$file" 2>/dev/null) || { printf 'unreadable'; return 0; }
  if [[ -z $last_line ]]; then
    printf 'empty'
    return 0
  fi
  if [[ $(awk -F'\t' '{print NF}' <<<"$last_line") != 7 ]]; then
    printf 'malformed'
    return 0
  fi
  # A well-formed seven-field line with an empty or unrecognised outcome is
  # not the same thing as a genuinely absent journal (empty string, above)
  # -- validate against the finite outcome vocabulary explicitly, rather
  # than returning the field's raw value, so the two can never collide.
  local outcome
  outcome=$(cut -f7 <<<"$last_line")
  case $outcome in
    started|verified_success|verified_rollback|rejected_before_mutation|recovery_required)
      printf '%s' "$outcome"
      ;;
    *)
      printf 'malformed'
      ;;
  esac
}
# Safe-to-proceed outcomes: either nothing happened, or the system is
# independently confirmed in a known-good state. Anything else -- an
# unresolved recovery_required, a dangling non-terminal line left by a run
# that never reached its own exit trap, or one of journal_last_outcome's
# own unreadable/empty/malformed sentinels -- blocks a new run.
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
# prints its own specific attended recovery commands. Verification covers
# running/selected identity and runtime health, and -- per the same
# acceptance bar as a fresh deployment -- effective boot selection, golden
# recovery readiness and consequential generated configuration: a rollback
# that restores a healthy running system but leaves the boot default
# pointing at the failed candidate, leaves golden degraded, or leaves a
# stale Ghostty/credential-helper writer result, is not fully verified
# either.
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
  if ! check_boot_selection "$previous"; then
    printf 'CRITICAL: rollback could not be verified: the effective boot default does not independently confirm the restored closure.\n' >&2
    return 1
  fi
  if ! check_golden_recovery "$previous"; then
    printf 'CRITICAL: rollback could not be verified: golden recovery readiness could not be independently confirmed.\n' >&2
    return 1
  fi
  if ! check_consequential_configuration; then
    printf 'CRITICAL: rollback could not be verified: consequential generated configuration could not be independently confirmed.\n' >&2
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
  last_outcome=$(journal_last_outcome "$journal_file")
  if [[ $mode == --execute ]] && ! journal_is_resolved "$last_outcome"; then
    case $last_outcome in
      unreadable)
        printf 'Refusing to start: the deployment journal exists but could not be read.\n' >&2
        ;;
      empty)
        printf "Refusing to start: the deployment journal exists but its last record is blank\n" >&2
        printf -- '-- a prior write may have been interrupted.\n' >&2
        ;;
      malformed)
        printf "Refusing to start: the deployment journal's last record is malformed.\n" >&2
        ;;
      *)
        printf 'Refusing to start: the previous deployment journal entry (%s) was never resolved.\n' \
          "$last_outcome" >&2
        ;;
    esac
    printf 'Inspect the actual system before doing anything else:\n' >&2
    printf '  readlink -e /run/current-system /nix/var/nix/profiles/system\n' >&2
    printf '  sudo bootctl status | sed -n "/Default Boot Loader Entry:/,/^$/p"\n' >&2
    printf '  helix-health --check\n' >&2
    printf 'Once reviewed, archive the journal to acknowledge it and continue:\n' >&2
    printf '  mv %s %s.reviewed.%s\n' "$journal_file" "$journal_file" "$(date +%s)" >&2
    exit 1
  fi

  scratch=
  staged=
  registered=0
  rollback_needed=0
  mutation_began=0
  on_exit() {
    local code=$?
    trap - EXIT INT TERM
    if [[ $mode == --execute ]]; then
      if [[ -z $outcome ]]; then
        if ((mutation_began)); then
          if ((rollback_needed)); then
            if verified_rollback_restore "$previous" "$previous_profile"; then
              outcome=verified_rollback
            else
              outcome=recovery_required
            fi
          else
            # Mutation happened and rollback is no longer appropriate (the
            # running system was already independently confirmed correct
            # and healthy), yet something failed afterward. Structurally,
            # this can never be reported as "nothing happened."
            outcome=recovery_required
          fi
        elif ((code != 0)); then
          outcome=rejected_before_mutation
        else
          outcome=verified_success
        fi
      fi
      if ! journal_write "$journal_file" "$commit" "$candidate" "$previous" "$previous_profile" exit "$outcome"; then
        printf "CRITICAL: could not durably record this deployment's outcome (%s) in the journal.\n" \
          "$outcome" >&2
        printf 'Treat this run as unresolved. The next invocation will refuse to start until\n' >&2
        printf 'you inspect the system and archive the journal:\n' >&2
        printf '  readlink -e /run/current-system /nix/var/nix/profiles/system\n' >&2
        printf '  sudo bootctl status | sed -n "/Default Boot Loader Entry:/,/^$/p"\n' >&2
        printf '  helix-health --check\n' >&2
        code=1
        # journal_write's own append (not merely its fsync) may already
        # have succeeded above: the terminal line can be sitting in the
        # file looking exactly like a confirmed, resolved outcome, even
        # though its durability was never confirmed. Left alone, the next
        # invocation's journal_is_resolved check would read that line and
        # proceed as if this run had cleanly succeeded -- silently
        # defeating the "treat this run as unresolved" promise above. A
        # second, best-effort append (not depending on its own fsync
        # succeeding either, and never looped or retried) reuses the
        # existing recovery_required outcome rather than introducing a new
        # one, so the last line the next invocation reads is never a clean
        # terminal outcome whose durability was unconfirmed.
        printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
          "$(date --iso-8601=seconds)" "$commit" "$candidate" "$previous" "$previous_profile" \
          exit recovery_required >> "$journal_file" 2>/dev/null || true
      fi
    fi
    cd -- "$source_checkout" || true
    if ((registered)); then
      if ! git_safe worktree remove -- "$staged"; then
        printf 'Temporary Git worktree retained for inspection: %s\n' "$staged" >&2
        exit "$code"
      fi
    fi
    if [[ -n $scratch ]]; then
      rm -f -- "$scratch/system" || true
      rmdir -- "$scratch" 2>/dev/null || true
    fi
    exit "$code"
  }
  trap on_exit EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM

  printf 'Checking storage capacity before validation...\n'
  preflight_capacity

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

  # The durable "started" record must exist and be confirmed written
  # *before* rollback is armed or any mutating command runs -- not after.
  # A failed initial write stops here, with nothing yet mutated and no
  # rollback attempted for a step that never began; rollback_needed and
  # mutation_began stay 0, so on_exit correctly reports
  # rejected_before_mutation, not a needless rollback of an untouched
  # system. This is also the line the next invocation sees if this process
  # is killed outright (SIGKILL, power loss) during or after activation:
  # the EXIT trap never runs and no "exit" line follows, so "started"
  # itself correctly blocks the next run until a human looks.
  if ! journal_write "$journal_file" "$commit" "$candidate" "$previous" "$previous_profile" switch started; then
    printf 'CRITICAL: could not durably record the start of this deployment in the journal.\n' >&2
    printf 'Refusing to proceed with activation.\n' >&2
    exit 1
  fi
  rollback_needed=1
  mutation_began=1
  printf 'Test-activating isolated candidate...\n'
  sudo -n "$candidate/bin/switch-to-configuration" test
  printf 'Checking candidate runtime health...\n'
  "$candidate/sw/bin/helix-health" --check
  printf 'Registering candidate as a system generation...\n'
  sudo -n nix-env --profile /nix/var/nix/profiles/system --set "$candidate"
  printf 'Selecting candidate as boot generation...\n'
  sudo -n "$candidate/bin/switch-to-configuration" switch

  printf 'Verifying the switch actually took effect...\n'
  current=$(readlink -e /run/current-system) || true
  selected=$(readlink -e /nix/var/nix/profiles/system) || true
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
  # mutation_began stays 1, so on_exit's own structure still reports
  # recovery_required, never rejected_before_mutation, for anything below.
  rollback_needed=0

  printf 'Checking the effective boot default...\n'
  check_boot_selection "$candidate"

  printf 'Checking golden recovery readiness...\n'
  check_golden_recovery "$candidate"

  printf 'Checking consequential generated configuration...\n'
  check_consequential_configuration

  outcome=verified_success
  printf 'Successful isolated deployment: %s\n' "$commit"
  printf 'Current system: %s\n' "$(readlink -f /nix/var/nix/profiles/system)"
  printf 'Protected previous generation: %s\n' "$previous"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
