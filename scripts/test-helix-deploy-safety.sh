#!/usr/bin/env bash
# Adversarial fixtures for the hardening added to helix-deploy-isolated.sh
# (GitHub issue #167 and its follow-up review): capacity preflight,
# boot-selection/golden-recovery/consequential-configuration checks,
# verified rollback, and journal-based interrupted-transaction discovery.
#
# The script's own main() is never invoked here -- that would need a real
# git remote matching the hardcoded origin allow-list, a real build and
# real sudo; scripts/test-helix-deploy-integration.sh covers main() itself,
# inside a fully isolated, mocked environment. This file sources the real
# file (its functions are pure and parameterised; main only runs when the
# file is executed, not sourced) and drives each function directly, with
# mocked commands on PATH where the real tool would need root, a real
# filesystem at capacity, or a real ESP. This exercises the actual
# functions the installed command runs, not a reimplementation of them.
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
script="$repo_root/scripts/helix-deploy-isolated.sh"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
unset TMPDIR

# shellcheck source=scripts/helix-deploy-isolated.sh
source "$script"

mock_bin="$scratch/bin"
mkdir -p "$mock_bin"
export PATH="$mock_bin:$PATH"

reset_mocks() {
  rm -rf -- "$mock_bin"
  mkdir -p "$mock_bin"
  hash -r
}
mock() {
  local name=$1
  cat > "$mock_bin/$name"
  chmod +x "$mock_bin/$name"
  # If $name was ever resolved before this exact mock existed (the real
  # binary, used successfully earlier in this same script, e.g. "sync" in
  # the non-mocked journal-write calls above), bash's command hash table
  # already points at that real path and will keep using it even though
  # mock_bin now has a higher-priority entry -- confirmed directly. `hash
  # -r` forces every future lookup to re-search PATH.
  hash -r
}
expect_fail() {
  local message=$1 marker=$2
  shift 2
  if "$@" 2>/tmp/helix-test-err; then
    printf '%s\n' "$message" >&2
    exit 1
  fi
  grep -Fq "$marker" /tmp/helix-test-err
  rm -f /tmp/helix-test-err
}

###############################################################################
# preflight_capacity / check_capacity
###############################################################################

df_mock_uniform() {
  # Every path reports the same mount (so $HOME/build-tmp checks are
  # skipped) except /boot, which must always be distinct to pass the new
  # independent-ESP-mount requirement.
  cat <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
case $out in
  avail) echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
  target) [[ $path == /boot ]] && echo /mocked-esp || echo /mocked-root ;;
esac
MOCK
}

reset_mocks
mock df <<< "$(df_mock_uniform)"
preflight_capacity

reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
case $out in
  avail) [[ $path == / ]] && echo 1000000 || echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
  target) [[ $path == /boot ]] && echo /mocked-esp || echo /mocked-root ;;
esac
MOCK
expect_fail 'Low root bytes unexpectedly passed the capacity preflight.' 'below the' preflight_capacity

reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
case $out in
  avail) echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) [[ $path == /nix/store ]] && echo 10 || echo 500000 ;;
  target) [[ $path == /boot ]] && echo /mocked-esp || echo /mocked-root ;;
esac
MOCK
expect_fail 'Low Nix store inodes unexpectedly passed the capacity preflight.' 'free inodes' preflight_capacity

# $HOME on its own filesystem is actually checked (every scenario above
# reports the same target for / and $HOME, so this dedicated branch would
# otherwise never run).
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
case $out in
  avail) [[ $path == "$HOME" ]] && echo 1000 || echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
  target)
    if [[ $path == "$HOME" ]]; then echo /mocked-home
    elif [[ $path == /boot ]]; then echo /mocked-esp
    else echo /mocked-root
    fi
    ;;
esac
MOCK
expect_fail 'Low home bytes on a distinct filesystem unexpectedly passed the capacity preflight.' 'home has' preflight_capacity

# The actual Nix builder's filesystem (/nix/var/nix -- not this shell's own
# TMPDIR, which a daemon-mediated sandboxed build never consults) is
# checked when it is its own mount, not assumed to share root's.
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
case $out in
  avail) [[ $path == /nix/var/nix ]] && echo 1000 || echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
  target)
    if [[ $path == /nix/var/nix ]]; then echo /mocked-builds
    elif [[ $path == /boot ]]; then echo /mocked-esp
    else echo /mocked-root
    fi
    ;;
esac
MOCK
expect_fail 'Low Nix-builder-filesystem bytes on a distinct mount unexpectedly passed the capacity preflight.' \
  'the Nix builder filesystem has' preflight_capacity

# Fail closed, not fail open, when identifying $HOME or the Nix builder
# filesystem's mount itself fails outright (distinct from the "shares
# root's mount, skip the dedicated check" case: an identification failure
# must never be silently treated as "nothing extra to check").
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
if [[ $out == target ]]; then
  # /, the Nix builder filesystem and /boot all resolve fine (the first
  # two share root's mount, so neither triggers its own dedicated check;
  # /boot is genuinely distinct, satisfying the independent-ESP-mount
  # check) -- only $HOME's own identification fails, isolating exactly
  # what this case tests.
  case $path in
    /|/nix/var/nix) echo /mocked-root; exit 0 ;;
    /boot) echo /mocked-esp; exit 0 ;;
    *) exit 1 ;;
  esac
fi
case $out in
  avail) echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
esac
MOCK
expect_fail 'An unidentifiable home-directory mount unexpectedly passed the capacity preflight.' \
  'could not determine the mount identity of' preflight_capacity

# The ESP must be verified as an actually distinct mount: if /boot resolves
# to the same filesystem as /, that is refused outright, never silently
# treated as "fine" using root's own free space.
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
case $out in
  avail) echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
  target) echo /mocked-root ;;
esac
MOCK
expect_fail 'An unmounted ESP unexpectedly passed the capacity preflight.' \
  'not an independently mounted filesystem' preflight_capacity

# A filesystem with no inode accounting (e.g. FAT32) is skipped, not
# failed. preflight_capacity itself asks for 0 inodes on the ESP, so this
# calls check_capacity directly with a nonzero floor to prove the itotal==0
# case is actually handled, not just unreachable in practice.
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; esac; done
case $out in
  avail) echo 300000000 ;;
  itotal) echo 0 ;;
esac
MOCK
check_capacity /boot 268435456 10000 'the ESP'

# An unmeasurable mount identity fails closed.
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
expect_fail 'An unmeasurable mount identity unexpectedly passed the capacity preflight.' \
  'could not determine the mount identity' preflight_capacity

# Regression guard for a real bug an earlier draft had: calling
# preflight_capacity through `if`, as expect_fail above does, exempts the
# *entire* function body from set -e while it runs as that if's condition
# -- confirmed directly (a deliberately failing command substitution
# inside a function still lets the function "succeed" to its own return,
# when that function is itself the condition of an if/while/until). That
# masked an unguarded `root_target=$(mount_target /)` silently aborting
# under set -e before its own crafted diagnostic ever printed, since
# main() calls preflight_capacity as a bare statement, not inside an if.
# This runs it the same way production does: bare, in a real subprocess.
bare_output=$(PATH="$mock_bin:$PATH" bash -c \
  'set -euo pipefail; source '"$(printf '%q' "$script")"'; preflight_capacity' 2>&1) && {
  printf 'A bare call to preflight_capacity with an unmeasurable mount identity unexpectedly succeeded.\n' >&2
  exit 1
}
if ! grep -Fq 'could not determine the mount identity' <<<"$bare_output"; then
  printf 'The crafted diagnostic did not print for a bare, non-if-wrapped call:\n%s\n' "$bare_output" >&2
  exit 1
fi

# Mount identity resolves fine (including a genuinely distinct ESP), but
# the actual measurement does not -- this must also fail closed, not just
# the identity check above.
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do
  if [[ $a == --output=target ]]; then
    path=${*: -1}
    [[ $path == /boot ]] && echo /mocked-esp || echo /mocked-root
    exit 0
  fi
done
exit 1
MOCK
expect_fail 'An unmeasurable filesystem unexpectedly passed the capacity preflight.' 'could not measure' \
  preflight_capacity

###############################################################################
# check_boot_selection
###############################################################################

# A single sudo mock drives cat (for both loader.conf and the entry it
# names)/bootctl/find for a given default-entry title/init, the EFI-
# effective entry's own ID (not merely its init=, which the actual
# generation-84 shape shows is not enough), and override presence,
# mirroring the real command sequence exactly: loader.conf is read, then
# its own named entry, then bootctl status, then efivarfs (both the
# persistent and one-shot override variables).
write_boot_selection_sudo_mock() {
  local entry_title=$1 entry_init=$2 status_id=$3 override=$4 oneshot_override=${5:-}
  mock sudo <<MOCK
#!/usr/bin/env bash
[[ \$1 == -n ]] && shift
case "\$1" in
  cat)
    case "\${*: -1}" in
      /boot/loader/loader.conf) printf 'default nixos-abc.conf\n' ;;
      /boot/loader/entries/nixos-abc.conf)
        printf 'title %s\n' '$entry_title'
        printf 'options init=$entry_init foo=bar\n'
        ;;
      *) exit 1 ;;
    esac
    ;;
  bootctl)
    printf 'Default Boot Loader Entry:\n'
    printf '    title: NixOS\n'
    printf '   source: /boot/loader/entries/%s\n' '$status_id'
    ;;
  find)
    pattern=""
    for a in "\$@"; do
      case \$a in
        LoaderEntryDefault-*) pattern=default ;;
        LoaderEntryOneShot-*) pattern=oneshot ;;
      esac
    done
    if [[ \$pattern == default && -n "$override" ]]; then
      printf '%s\n' "$override"
    elif [[ \$pattern == oneshot && -n "$oneshot_override" ]]; then
      printf '%s\n' "$oneshot_override"
    fi
    ;;
  *) "\$@" ;;
esac
MOCK
}

reset_mocks
write_boot_selection_sudo_mock 'NixOS' /nix/store/cand/init 'nixos-abc.conf' ''
check_boot_selection /nix/store/cand

# The actual physical-host shape, reproduced exactly: bootctl's own
# "source:" line is not a bare path -- it appends a parenthetical note of
# which partition the entry was found on (confirmed directly against
# Helix itself: "... (on the EFI System Partition)"). Entry identity must
# still resolve correctly despite it, not be defeated by a descriptive
# suffix that was never part of the filename.
reset_mocks
write_boot_selection_sudo_mock 'NixOS' /nix/store/cand/init \
  'nixos-abc.conf (on the EFI System Partition)' ''
check_boot_selection /nix/store/cand

# The actual generation-84 incident, reproduced exactly: production and a
# named candidate profile reference the *identical* closure, so checking
# init= alone would never catch it -- loader.conf's default resolves to
# the named profile's own bracketed title, not production's plain one,
# even though both entries' init= is the same closure.
reset_mocks
write_boot_selection_sudo_mock 'NixOS [helix-candidate-2611]' /nix/store/cand/init 'nixos-abc.conf' ''
expect_fail 'The same-closure title collision unexpectedly passed.' 'default-selection collision' \
  check_boot_selection /nix/store/cand

# loader.conf's own default entry references a different closure outright
# (the same documented collision, this time via a genuinely different
# closure rather than just a different title).
reset_mocks
write_boot_selection_sudo_mock 'NixOS' /nix/store/other/init 'nixos-abc.conf' ''
expect_fail 'loader.conf default-entry collision unexpectedly passed.' 'default-selection collision' \
  check_boot_selection /nix/store/cand

# loader.conf agrees with the candidate, but the EFI-effective default
# resolves to a *different entry ID* -- a stale override, caught even
# though nothing here claims the two entries' closures differ (they are
# never compared at this step; only identity is).
reset_mocks
write_boot_selection_sudo_mock 'NixOS' /nix/store/cand/init 'nixos-stale.conf' ''
expect_fail 'A stale EFI override (by entry identity) unexpectedly passed.' 'stale EFI override' \
  check_boot_selection /nix/store/cand

# Both agree and correctly reference the candidate, but a persistent EFI
# override is nonetheless present in efivarfs -- detected even though it
# currently resolves correctly, per the documented forward-looking hazard.
reset_mocks
write_boot_selection_sudo_mock 'NixOS' /nix/store/cand/init 'nixos-abc.conf' \
  /sys/firmware/efi/efivars/LoaderEntryDefault-1234
expect_fail 'A persistent-but-currently-correct EFI override unexpectedly passed.' \
  'persistent EFI boot-default override' check_boot_selection /nix/store/cand

# A one-shot EFI override is checked independently of the persistent one.
reset_mocks
write_boot_selection_sudo_mock 'NixOS' /nix/store/cand/init 'nixos-abc.conf' '' \
  /sys/firmware/efi/efivars/LoaderEntryOneShot-5678
expect_fail 'A one-shot EFI override unexpectedly passed.' 'one-shot EFI boot-default override' \
  check_boot_selection /nix/store/cand

# A failed efivarfs inspection (nonzero find, not merely an empty result)
# fails closed -- never silently treated as "confirmed no override."
reset_mocks
mock sudo <<MOCK
#!/usr/bin/env bash
[[ \$1 == -n ]] && shift
case "\$1" in
  cat)
    case "\${*: -1}" in
      /boot/loader/loader.conf) printf 'default nixos-abc.conf\n' ;;
      *) printf 'title NixOS\noptions init=/nix/store/cand/init foo=bar\n' ;;
    esac
    ;;
  bootctl)
    printf 'Default Boot Loader Entry:\n    title: NixOS\n   source: /boot/loader/entries/nixos-abc.conf\n'
    ;;
  find) exit 1 ;;
  *) "\$@" ;;
esac
MOCK
expect_fail 'A failed efivarfs inspection unexpectedly passed as "no override".' \
  'Could not inspect efivarfs' check_boot_selection /nix/store/cand

# loader.conf itself cannot be read.
reset_mocks
mock sudo <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
expect_fail 'An unreadable loader.conf unexpectedly passed.' 'Could not read /boot/loader/loader.conf' \
  check_boot_selection /nix/store/cand

###############################################################################
# check_golden_recovery
###############################################################################

reset_mocks
mkdir -p "$scratch/golden-ok/sw/bin"
cat > "$scratch/golden-ok/sw/bin/helix-golden-recovery-status" <<'MOCK'
#!/usr/bin/env bash
[[ $1 == --verify-boot-entry ]]
MOCK
chmod +x "$scratch/golden-ok/sw/bin/helix-golden-recovery-status"
mock sudo <<'MOCK'
#!/usr/bin/env bash
shift
"$@"
MOCK
check_golden_recovery "$scratch/golden-ok"

reset_mocks
mkdir -p "$scratch/golden-bad/sw/bin"
cat > "$scratch/golden-bad/sw/bin/helix-golden-recovery-status" <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
chmod +x "$scratch/golden-bad/sw/bin/helix-golden-recovery-status"
mock sudo <<'MOCK'
#!/usr/bin/env bash
shift
"$@"
MOCK
expect_fail 'Degraded golden recovery unexpectedly passed.' 'could not be independently verified' \
  check_golden_recovery "$scratch/golden-bad"

expect_fail 'A missing golden-recovery tool unexpectedly passed.' 'no golden-recovery reporting tool' \
  check_golden_recovery "$scratch/golden-missing"

###############################################################################
# check_consequential_configuration
###############################################################################

mkdir -p "$scratch/config/etc" "$scratch/config/home/.config/ghostty"
printf 'theme = fern\n' > "$scratch/config/etc/config.ghostty"
cp "$scratch/config/etc/config.ghostty" "$scratch/config/home/.config/ghostty/config.ghostty"
printf '[credential "https://github.com"]\n\thelper = \n\thelper = !gh auth git-credential\n' \
  > "$scratch/config/home/.gitconfig"

mock_consequential_systemctl() {
  local ghostty_result=$1 git_result=$2
  mock systemctl <<MOCK
#!/usr/bin/env bash
case "\$*" in
  '--user show-environment') exit 0 ;;
  '--user show -p Result --value helix-ghostty-config.service') printf '%s\n' '$ghostty_result' ;;
  '--user show -p Result --value helix-git-credential-helper.service') printf '%s\n' '$git_result' ;;
  *) printf 'Unexpected mocked systemctl call: %s\n' "\$*" >&2; exit 2 ;;
esac
MOCK
}

reset_mocks
mock_consequential_systemctl success success
check_consequential_configuration "$scratch/config/etc/config.ghostty" \
  "$scratch/config/home/.config/ghostty/config.ghostty" "$scratch/config/home/.gitconfig"

reset_mocks
mock systemctl <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
expect_fail 'No user session unexpectedly passed.' 'No user session is available' \
  check_consequential_configuration "$scratch/config/etc/config.ghostty" \
  "$scratch/config/home/.config/ghostty/config.ghostty" "$scratch/config/home/.gitconfig"

reset_mocks
mock_consequential_systemctl failed success
expect_fail 'A failed Ghostty writer result unexpectedly passed.' 'did not report success' \
  check_consequential_configuration "$scratch/config/etc/config.ghostty" \
  "$scratch/config/home/.config/ghostty/config.ghostty" "$scratch/config/home/.gitconfig"

# The service reports success, but the deployed file does not actually
# match the generated source -- demonstrating that a writer which fails
# while preserving an older valid file (rather than a failed unit) is
# still caught, because the content, not just the unit result, is checked.
reset_mocks
mock_consequential_systemctl success success
printf 'theme = STALE\n' > "$scratch/config/home/.config/ghostty/config.ghostty"
expect_fail 'A stale deployed Ghostty config unexpectedly passed despite a successful unit result.' \
  'does not match the generated source' \
  check_consequential_configuration "$scratch/config/etc/config.ghostty" \
  "$scratch/config/home/.config/ghostty/config.ghostty" "$scratch/config/home/.gitconfig"
cp "$scratch/config/etc/config.ghostty" "$scratch/config/home/.config/ghostty/config.ghostty"

reset_mocks
mock_consequential_systemctl success failed
expect_fail 'A failed git-credential-helper result unexpectedly passed.' 'did not report success' \
  check_consequential_configuration "$scratch/config/etc/config.ghostty" \
  "$scratch/config/home/.config/ghostty/config.ghostty" "$scratch/config/home/.gitconfig"

reset_mocks
mock_consequential_systemctl success success
printf '[credential "https://github.com"]\n\thelper = something-else\n' > "$scratch/config/home/.gitconfig"
expect_fail 'A wrong credential helper unexpectedly passed despite a successful unit result.' \
  'not configured as expected' \
  check_consequential_configuration "$scratch/config/etc/config.ghostty" \
  "$scratch/config/home/.config/ghostty/config.ghostty" "$scratch/config/home/.gitconfig"

###############################################################################
# verified_rollback_restore
###############################################################################

reset_mocks
mkdir -p "$scratch/previous/sw/bin" "$scratch/previous/bin"
cat > "$scratch/previous/sw/bin/helix-health" <<'MOCK'
#!/usr/bin/env bash
[[ $1 == --check ]]
exit 0
MOCK
chmod +x "$scratch/previous/sw/bin/helix-health"
cat > "$scratch/previous/sw/bin/helix-golden-recovery-status" <<'MOCK'
#!/usr/bin/env bash
[[ $1 == --verify-boot-entry ]]
MOCK
chmod +x "$scratch/previous/sw/bin/helix-golden-recovery-status"
cat > "$scratch/previous/bin/switch-to-configuration" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous/bin/switch-to-configuration"
mock sudo <<MOCK
#!/usr/bin/env bash
[[ \$1 == -n ]] && shift
case "\$1" in
  nix-env) exit 0 ;;
  cat)
    case "\${*: -1}" in
      /boot/loader/loader.conf) printf 'default nixos-abc.conf\n' ;;
      *) printf 'title NixOS\noptions init=$scratch/previous/init foo=bar\n' ;;
    esac
    ;;
  bootctl) printf 'Default Boot Loader Entry:\n    title: NixOS\n   source: /boot/loader/entries/nixos-abc.conf\n' ;;
  find) ;;
  *) "\$@" ;;
esac
MOCK
mock readlink <<MOCK
#!/usr/bin/env bash
case "\$*" in
  '-e /run/current-system'|'-e /nix/var/nix/profiles/system') printf '%s\n' '$scratch/previous' ;;
  *) command readlink "\$@" ;;
esac
MOCK
# Rollback now also verifies consequential configuration, per the same
# acceptance bar as a fresh deployment.
mock systemctl <<'MOCK'
#!/usr/bin/env bash
case "$*" in
  '--user show-environment') exit 0 ;;
  '--user show -p Result --value helix-ghostty-config.service') printf 'success\n' ;;
  '--user show -p Result --value helix-git-credential-helper.service') printf 'success\n' ;;
  *) printf 'Unexpected mocked systemctl call: %s\n' "$*" >&2; exit 2 ;;
esac
MOCK
mock cmp <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
mock git <<'MOCK'
#!/usr/bin/env bash
printf '!gh auth git-credential\n'
MOCK
if ! verified_rollback_restore "$scratch/previous" "$scratch/previous-profile" 2>/tmp/helix-test-rollback-out; then
  printf 'A clean rollback was unexpectedly reported as unverified.\n' >&2
  cat /tmp/helix-test-rollback-out >&2
  exit 1
fi
grep -Fq 'Rollback verified' /tmp/helix-test-rollback-out
rm -f /tmp/helix-test-rollback-out

# --- verified rollback: switch-to-configuration fails -> recovery_required
reset_mocks
mkdir -p "$scratch/previous2/sw/bin" "$scratch/previous2/bin"
cat > "$scratch/previous2/sw/bin/helix-health" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous2/sw/bin/helix-health"
cat > "$scratch/previous2/bin/switch-to-configuration" <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
chmod +x "$scratch/previous2/bin/switch-to-configuration"
mock sudo <<'MOCK'
#!/usr/bin/env bash
shift
[[ $1 == nix-env ]] && exit 0
"$@"
MOCK
if verified_rollback_restore "$scratch/previous2" "$scratch/previous2-profile" 2>/tmp/helix-test-rollback-out; then
  printf 'A failed switch-to-configuration during rollback was unexpectedly verified.\n' >&2
  exit 1
fi
grep -Fq 'could not be verified' /tmp/helix-test-rollback-out
rm -f /tmp/helix-test-rollback-out

# --- verified rollback: expired sudo credential (sudo -n fails outright) -
reset_mocks
mock sudo <<'MOCK'
#!/usr/bin/env bash
[[ $1 == -n ]] && exit 1
MOCK
if verified_rollback_restore "/nix/store/does-not-matter" "/nix/store/does-not-matter-profile" \
  2>/tmp/helix-test-rollback-out; then
  printf 'An expired sudo credential during rollback was unexpectedly verified.\n' >&2
  exit 1
fi
grep -Fq 'could not be verified' /tmp/helix-test-rollback-out
rm -f /tmp/helix-test-rollback-out

# --- verified rollback: identity/health are fine but boot selection is not
reset_mocks
mkdir -p "$scratch/previous3/sw/bin" "$scratch/previous3/bin"
cat > "$scratch/previous3/sw/bin/helix-health" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous3/sw/bin/helix-health"
cat > "$scratch/previous3/bin/switch-to-configuration" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous3/bin/switch-to-configuration"
mock sudo <<MOCK
#!/usr/bin/env bash
[[ \$1 == -n ]] && shift
case "\$1" in
  nix-env) exit 0 ;;
  cat)
    case "\${*: -1}" in
      /boot/loader/loader.conf) printf 'default nixos-abc.conf\n' ;;
      *) printf 'title NixOS\noptions init=/nix/store/wrong/init foo=bar\n' ;;
    esac
    ;;
  bootctl) printf 'Default Boot Loader Entry:\n    title: NixOS\n   source: /boot/loader/entries/nixos-abc.conf\n' ;;
  find) ;;
  *) "\$@" ;;
esac
MOCK
mock readlink <<MOCK
#!/usr/bin/env bash
case "\$*" in
  '-e /run/current-system'|'-e /nix/var/nix/profiles/system') printf '%s\n' '$scratch/previous3' ;;
  *) command readlink "\$@" ;;
esac
MOCK
if verified_rollback_restore "$scratch/previous3" "$scratch/previous3-profile" 2>/tmp/helix-test-rollback-out; then
  printf 'A rollback with an unconfirmable boot default was unexpectedly verified.\n' >&2
  exit 1
fi
grep -Fq 'effective boot default' /tmp/helix-test-rollback-out
rm -f /tmp/helix-test-rollback-out

# --- verified rollback: identity/health/boot selection/golden are all
# fine, but consequential configuration cannot be confirmed afterward --
# directly exercises verified_rollback_restore's own
# check_consequential_configuration call, not only the integration
# fixture's end-to-end version of the same scenario.
reset_mocks
mkdir -p "$scratch/previous4/sw/bin" "$scratch/previous4/bin"
cat > "$scratch/previous4/sw/bin/helix-health" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous4/sw/bin/helix-health"
cat > "$scratch/previous4/sw/bin/helix-golden-recovery-status" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous4/sw/bin/helix-golden-recovery-status"
cat > "$scratch/previous4/bin/switch-to-configuration" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous4/bin/switch-to-configuration"
mock sudo <<MOCK
#!/usr/bin/env bash
[[ \$1 == -n ]] && shift
case "\$1" in
  nix-env) exit 0 ;;
  cat)
    case "\${*: -1}" in
      /boot/loader/loader.conf) printf 'default nixos-abc.conf\n' ;;
      *) printf 'title NixOS\noptions init=$scratch/previous4/init foo=bar\n' ;;
    esac
    ;;
  bootctl) printf 'Default Boot Loader Entry:\n    title: NixOS\n   source: /boot/loader/entries/nixos-abc.conf\n' ;;
  find) ;;
  *) "\$@" ;;
esac
MOCK
mock readlink <<MOCK
#!/usr/bin/env bash
case "\$*" in
  '-e /run/current-system'|'-e /nix/var/nix/profiles/system') printf '%s\n' '$scratch/previous4' ;;
  *) command readlink "\$@" ;;
esac
MOCK
mock systemctl <<'MOCK'
#!/usr/bin/env bash
case "$*" in
  '--user show-environment') exit 0 ;;
  '--user show -p Result --value helix-ghostty-config.service') printf 'failed\n' ;;
  '--user show -p Result --value helix-git-credential-helper.service') printf 'success\n' ;;
  *) printf 'Unexpected mocked systemctl call: %s\n' "$*" >&2; exit 2 ;;
esac
MOCK
if verified_rollback_restore "$scratch/previous4" "$scratch/previous4-profile" 2>/tmp/helix-test-rollback-out; then
  printf 'A rollback with unconfirmable consequential configuration was unexpectedly verified.\n' >&2
  exit 1
fi
grep -Fq 'consequential generated configuration could not be independently confirmed' /tmp/helix-test-rollback-out
rm -f /tmp/helix-test-rollback-out

###############################################################################
# journal: absent / non-terminal / unreadable / empty / malformed
###############################################################################

journal_tmp=$(mktemp)
rm -f "$journal_tmp"
[[ $(journal_last_outcome "$journal_tmp") == '' ]]
journal_is_resolved "$(journal_last_outcome "$journal_tmp")"

journal_tmp=$(mktemp)
journal_write "$journal_tmp" commit123 /nix/store/cand /nix/store/prev /nix/store/prev-profile switch started
if journal_is_resolved "$(journal_last_outcome "$journal_tmp")"; then
  printf 'A dangling non-terminal journal line was unexpectedly treated as resolved.\n' >&2
  exit 1
fi
journal_write "$journal_tmp" commit123 /nix/store/cand /nix/store/prev /nix/store/prev-profile exit verified_rollback
journal_is_resolved "$(journal_last_outcome "$journal_tmp")"
rm -f "$journal_tmp"

# An existing-but-empty journal is treated as suspicious, not absent.
journal_tmp=$(mktemp)
[[ $(journal_last_outcome "$journal_tmp") == 'empty' ]]
if journal_is_resolved "$(journal_last_outcome "$journal_tmp")"; then
  printf 'An empty-but-existing journal was unexpectedly treated as resolved.\n' >&2
  exit 1
fi
rm -f "$journal_tmp"

# A malformed (wrong field count) last record is never treated as resolved.
journal_tmp=$(mktemp)
printf 'not\ta\tvalid\trecord\n' > "$journal_tmp"
[[ $(journal_last_outcome "$journal_tmp") == 'malformed' ]]
if journal_is_resolved "$(journal_last_outcome "$journal_tmp")"; then
  printf 'A malformed journal record was unexpectedly treated as resolved.\n' >&2
  exit 1
fi
rm -f "$journal_tmp"

# An unreadable journal (permission denied) is never treated as resolved.
journal_tmp=$(mktemp)
journal_write "$journal_tmp" commit123 /nix/store/cand /nix/store/prev /nix/store/prev-profile exit verified_success
chmod 000 "$journal_tmp"
if [[ $EUID -ne 0 ]]; then
  [[ $(journal_last_outcome "$journal_tmp") == 'unreadable' ]]
  if journal_is_resolved "$(journal_last_outcome "$journal_tmp")"; then
    printf 'An unreadable journal was unexpectedly treated as resolved.\n' >&2
    exit 1
  fi
fi
chmod 600 "$journal_tmp"
rm -f "$journal_tmp"

# journal_write itself fails (e.g. the containing directory does not
# exist) and must report failure rather than silently succeeding.
if journal_write "$scratch/no-such-directory/journal" commit123 /nix/store/cand /nix/store/prev \
  /nix/store/prev-profile exit verified_success 2>/dev/null; then
  printf 'A journal write to a nonexistent directory unexpectedly succeeded.\n' >&2
  exit 1
fi

# A durability (fsync) failure specifically -- as opposed to the append
# itself failing, above -- must also be propagated, never swallowed: the
# line is already on disk at this point, but an outcome that could not be
# *confirmed* durable must not be treated as if it were.
reset_mocks
mock sync <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
journal_tmp=$(mktemp)
if journal_write "$journal_tmp" commit123 /nix/store/cand /nix/store/prev /nix/store/prev-profile \
  exit verified_success 2>/dev/null; then
  printf 'A journal write whose fsync failed was unexpectedly reported as successful.\n' >&2
  exit 1
fi
rm -f "$journal_tmp"
reset_mocks

# A well-formed seven-field line whose outcome field is non-empty but not
# one of the recognised outcomes (as opposed to empty, tested above) must
# also be rejected as malformed, not passed through as if it were a real,
# if unresolved, outcome.
journal_tmp=$(mktemp)
printf 'ts\tc\tcand\tprev\tprof\texit\tnot-a-real-outcome\n' > "$journal_tmp"
[[ $(journal_last_outcome "$journal_tmp") == 'malformed' ]]
if journal_is_resolved "$(journal_last_outcome "$journal_tmp")"; then
  printf 'A garbage, non-empty outcome field was unexpectedly treated as resolved.\n' >&2
  exit 1
fi
rm -f "$journal_tmp"

###############################################################################
# structural guard: journal "started" precedes the first mutating command
###############################################################################

# main() must record "started" before the first mutating activation
# command, not only at exit -- otherwise a SIGKILL during activation (the
# EXIT trap never runs) leaves no new journal line at all, and the next
# invocation would see only the prior run's resolved outcome and proceed as
# if nothing happened.
started_line=$(grep -n 'journal_write .* switch started' "$script" | head -n1 | cut -d: -f1)
test_activate_line=$(grep -n 'switch-to-configuration" test$' "$script" | head -n1 | cut -d: -f1)
[[ -n $started_line && -n $test_activate_line && $started_line -lt $test_activate_line ]] || {
  printf 'The "switch started" journal entry is missing or not written before test-activation.\n' >&2
  exit 1
}
# rollback_needed must be armed strictly *after* the "started" journal
# write is confirmed, not before: a failed initial write must not leave
# rollback (or mutation_began) armed for a step that never actually began.
rollback_armed_line=$(grep -n '^  rollback_needed=1$' "$script" | head -n1 | cut -d: -f1)
[[ -n $rollback_armed_line && $started_line -lt $rollback_armed_line ]] || {
  printf 'rollback_needed is armed before the "started" journal write is confirmed.\n' >&2
  exit 1
}
# mutation_began is set alongside rollback_needed=1 (also after the
# confirmed write) and is never cleared again, so a post-switch failure
# cannot structurally become rejected_before_mutation.
mutation_began_set_line=$(grep -n '^  mutation_began=1$' "$script" | head -n1 | cut -d: -f1)
[[ -n $mutation_began_set_line && $started_line -lt $mutation_began_set_line \
  && $mutation_began_set_line -lt $test_activate_line ]] || {
  printf 'mutation_began is not set strictly between the confirmed journal write and test-activation.\n' >&2
  exit 1
}
# Exactly one initial declaration (0) and one set-to-1 -- anything else
# means mutation_began is being cleared again somewhere, defeating its
# purpose.
init_count=$(grep -c '^  mutation_began=0$' "$script")
set_count=$(grep -c '^  mutation_began=1$' "$script")
mutation_began_init_line=$(grep -n '^  mutation_began=0$' "$script" | head -n1 | cut -d: -f1)
if [[ $init_count != 1 || $set_count != 1 || $mutation_began_init_line -ge $mutation_began_set_line ]]; then
  printf 'mutation_began is declared or set an unexpected number of times, or out of order.\n' >&2
  exit 1
fi

printf 'Deployment safety fixtures passed.\n'
