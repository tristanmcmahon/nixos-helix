#!/usr/bin/env bash
# kvm-access-check: after deploying system/virtualisation.nix and rebooting,
# prove the hardening took effect and that ordinary virtualisation survived.
# Run as the owner from the checkout, after logging in again; no sudo.
#
#   1. kvm_amd nested=0
#   2. /dev/kvm, /dev/vhost-net, /dev/vhost-vsock are 0660 root:kvm
#   3. the owner's session holds the kvm group
#   4. a sandboxed Nix build with the `kvm` feature (as nixos-test runs) opens
#      /dev/kvm read-write: the sandbox drops supplementary groups, so this
#      exercises the group:nixbld:rw ACL rather than kvm membership
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=/dev/null
source "$repo_root/scripts/release-environment.sh" >/dev/null

failures=0
pass() { printf 'PASS  %s\n' "$1"; }
fail() {
  printf 'FAIL  %s\n' "$1"
  failures=$((failures + 1))
}

nested=$(cat /sys/module/kvm_amd/parameters/nested 2>/dev/null || printf 'unreadable')
if [[ $nested == 0 || $nested == N ]]; then pass "kvm_amd nested=$nested"; else fail "kvm_amd nested=$nested (need 0; reboot after activation)"; fi
for device in /dev/kvm /dev/vhost-net /dev/vhost-vsock; do
  mode=$(stat -c '%a %U:%G' "$device" 2>/dev/null || printf 'missing')
  if [[ $mode == '660 root:kvm' ]]; then pass "$device $mode"; else fail "$device $mode (need 660 root:kvm)"; fi
done
if id -nG | tr ' ' '\n' | grep -qx kvm; then pass 'this session holds the kvm group'; else fail 'this session lacks the kvm group (log in again after activation)'; fi

# The probe proves the ACL only while /dev/kvm is no longer world-writable:
# on a 0666 node it would pass for the wrong reason, so it is not run then.
if [[ $(stat -c '%a %U:%G' /dev/kvm 2>/dev/null) != '660 root:kvm' ]]; then
  fail 'sandboxed kvm-feature Nix build: not run, /dev/kvm is not 660 root:kvm yet (a pass would prove nothing)'
else
  nonce=$(date +%s%N)
  probe=$(nix-build --no-out-link --max-jobs 1 --argstr nonce "$nonce" "$repo_root/tests/kvm-access-probe.nix")
  result=$(<"$probe")
  if [[ $result == open ]]; then
    pass 'a sandboxed kvm-feature Nix build opens /dev/kvm through the nixbld ACL (nixos-test VMs keep KVM)'
  else
    fail "a sandboxed kvm-feature Nix build reports: $result (nixos-test VMs would fall back to TCG)"
  fi
fi

if ((failures)); then
  printf '\nFAIL: %d check(s) failed.\n' "$failures"
  exit 1
fi
printf '\nPASS: host virtualisation hardening is active and ordinary virtualisation works.\n'
