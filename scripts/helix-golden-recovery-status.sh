#!/usr/bin/env bash

# Read-only recovery-readiness reporting for Helix's golden baseline. This is
# deliberately not part of helix-health --check: a degraded or unconfigured
# golden baseline must never gate ordinary workstation boot or promotion
# (docs/survivability-contract.md's recovery-readiness plane).
#
# system/golden-recovery.nix prepends golden_profile_name, golden_closure
# and golden_gc_root.

set -euo pipefail

: "${golden_profile_name:?golden_profile_name is not set}"
: "${golden_closure:?golden_closure is not set}"
: "${golden_gc_root:?golden_gc_root is not set}"

usage() {
  printf 'Usage: %s [--verify-boot-entry]\n' "${0##*/}"
  printf 'Report golden-recovery readiness. --verify-boot-entry additionally\n'
  printf 'checks the ESP boot entry and requires root (run it with sudo).\n'
}

verify_boot_entry=0
case ${1:-} in
  "") ;;
  --verify-boot-entry) verify_boot_entry=1 ;;
  --help | -h)
    usage
    exit 0
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac

status=PASS
fail() {
  printf 'FAIL: %s\n' "$*" >&2
  status=FAIL
}
warn() {
  printf 'WARN: %s\n' "$*" >&2
  [[ $status == FAIL ]] || status=WARN
}

printf 'Golden recovery baseline\n'
printf '  Profile:  %s\n' "$golden_profile_name"
printf '  Closure:  %s\n' "$golden_closure"
printf '  GC root:  %s\n' "$golden_gc_root"

if [[ -e $golden_gc_root ]]; then
  gc_target=$(readlink -f "$golden_gc_root" 2>/dev/null || printf '')
  if [[ $gc_target == "$golden_closure" ]]; then
    printf '  GC root status: OK\n'
  else
    fail "GC root points at $gc_target, not the declared closure"
  fi
else
  fail "GC root is missing: $golden_gc_root"
fi

profile_link="/nix/var/nix/profiles/system-profiles/$golden_profile_name"
profile_generation=""
if [[ -e $profile_link ]]; then
  if profile_generation=$(golden_profile_current_generation "$profile_link" "$golden_profile_name"); then
    printf '  Named profile generation: %s\n' "$profile_generation"
  else
    fail "Cannot determine named profile generation: $profile_link"
  fi
  profile_target=$(readlink -f "$profile_link" 2>/dev/null || printf '')
  if [[ $profile_target == "$golden_closure" ]]; then
    printf '  Named profile status: OK\n'
  else
    fail "Named profile $golden_profile_name points at $profile_target, not the declared closure"
  fi
else
  fail "Named profile is missing: $profile_link (the systemd-boot entry depends on this)"
fi

if nix-store --query --hash "$golden_closure" >/dev/null 2>&1; then
  printf '  Store path status: valid\n'
else
  fail "Declared closure is not a valid store path: $golden_closure"
fi

if ((verify_boot_entry)); then
  if [[ $EUID -ne 0 ]]; then
    fail '--verify-boot-entry requires root; rerun with sudo'
  elif [[ -z $profile_generation ]]; then
    fail "Cannot verify boot entry without named profile generation"
  else
    entry="/boot/loader/entries/nixos-${golden_profile_name}-generation-${profile_generation}.conf"
    if [[ -r $entry ]]; then
      printf '  Boot entry: present (%s)\n' "$entry"
      if grep -q '^linux /' "$entry" && grep -q '^initrd /' "$entry"; then
        kernel_rel=$(sed -n 's/^linux \///p' "$entry")
        initrd_rel=$(sed -n 's/^initrd \///p' "$entry")
        if [[ -r "/boot/$kernel_rel" && -r "/boot/$initrd_rel" ]]; then
          printf '  Boot artifacts: present on the ESP\n'
        else
          fail "Boot entry references missing ESP files ($kernel_rel / $initrd_rel)"
        fi
      else
        fail "Boot entry is missing linux/initrd lines: $entry"
      fi
    else
      fail "Boot entry is missing: $entry"
    fi
  fi
else
  warn 'boot-entry/ESP artifacts not checked (needs root): rerun with sudo --verify-boot-entry'
fi

printf 'Golden recovery readiness: %s\n' "$status"
[[ $status == FAIL ]] && exit 1
exit 0
