#!/usr/bin/env bash
# helix-ci-activation-check [--benign RECIPE=DIR]...
#
# The Helix CI increment 2 activation checklist (docs/helix-ci.md), run by
# the owner after deploying with helix.ci.enable = true. It prints PASS or
# FAIL for each item and exits non-zero unless every item passed:
#
#   1. host hardening is active: kvm_amd nested=0; /dev/kvm, /dev/vhost-net
#      and /dev/vhost-vsock are 0660 root:kvm (increment 0)
#   2. guest-root probe: CPUID SVM bit clear, setting EFER.SVME raises #GP,
#      module loading, io_uring and user namespaces locked, lo only, exactly
#      vda/vdb/vdc (review B1, M3)
#   3. Cloud Hypervisor: explicit raw image type and backing_files=off are
#      accepted, the serial port carries markers, the console carries guest
#      output, a guest reset ends the VMM and the guest-written qcow2 header
#      stays raw bytes in a 64 MiB file (H7)
#   4. the posture probe, in each recipe's real template, is denied home,
#      the NAS and game mounts, /run/user, secrets, state, the ledger, D-Bus,
#      journald, userdb, GPU and vhost devices, the LAN and Ollama, and
#      other processes; its `systemctl show` equals the job's (M1, M13)
#   5. effective limits: each job template reports exactly the generated
#      values, and a deliberately mis-set MemoryMax in a runtime drop-in is
#      refused as neutral (M5)
#   6. optional first benign runs: --benign RECIPE=DIR runs that recipe on
#      DIR's HEAD and requires success (boot, total, memory.peak printed)
#
# It boots VMs, so a game must not be running. It needs sudo for
# helix-ci-submit and for the temporary drop-in of item 5, which it removes.
set -euo pipefail

recipes=(@recipes@)
benign=()
while (($#)); do
  case $1 in
    --benign)
      [[ ${2:-} == *=* ]] || { printf 'Usage: %s [--benign RECIPE=DIR]...\n' "${0##*/}" >&2; exit 2; }
      benign+=("$2")
      shift 2
      ;;
    *)
      printf 'Usage: %s [--benign RECIPE=DIR]...\n' "${0##*/}" >&2
      exit 2
      ;;
  esac
done

if [[ -e /run/helix-resources/gaming ]]; then
  printf 'A game is running; run the activation check when the arbiter is idle.\n' >&2
  exit 75
fi

failures=0
pass() { printf 'PASS  %s\n' "$1"; }
fail() {
  printf 'FAIL  %s\n' "$1"
  failures=$((failures + 1))
}
# Run a submit mode; print its record indented; succeed when it passed.
submit() {
  local out status=0
  out=$(sudo helix-ci-submit "$@") || status=$?
  printf '%s\n' "$out" | sed 's/^/      /'
  return "$status"
}

printf '== 1. host hardening (increment 0)\n'
nested=$(cat /sys/module/kvm_amd/parameters/nested 2>/dev/null || printf 'unreadable')
if [[ $nested == 0 || $nested == N ]]; then pass "kvm_amd nested=$nested"; else fail "kvm_amd nested=$nested (need 0; reboot after activating increment 0)"; fi
for device in /dev/kvm /dev/vhost-net /dev/vhost-vsock; do
  mode=$(stat -c '%a %U:%G' "$device" 2>/dev/null || printf 'missing')
  if [[ $mode == '660 root:kvm' ]]; then pass "$device $mode"; else fail "$device $mode (need 660 root:kvm)"; fi
done

printf '== 2 and 3. guest-root probe and Cloud Hypervisor behaviour\n'
help=$(@cloudHypervisor@ --help 2>&1)
for needle in 'image_type=' 'backing_files=on|off' '--guest-reset-action' 'nested=on|off'; do
  if grep -qF -- "$needle" <<<"$help"; then pass "cloud-hypervisor accepts $needle"; else fail "cloud-hypervisor lacks $needle (switch to Firecracker before activation)"; fi
done
if submit guest-probe; then
  pass 'guest-root probe: SVM hidden, EFER.SVME #GP, lock-down, devices; serial, console, reset and raw result disk'
else
  fail 'guest-root probe (see the checks above)'
fi

printf '== 4. posture probe in the real job templates\n'
for recipe in "${recipes[@]}"; do
  if submit posture --recipe "$recipe"; then pass "posture probe in helix-ci-job-$recipe@"; else fail "posture probe in helix-ci-job-$recipe@"; fi
done

printf '== 5. effective limits\n'
for recipe in "${recipes[@]}"; do
  instance=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
  if submit properties --recipe "$recipe" --instance "$instance"; then
    pass "helix-ci-job-$recipe@ reports the generated limits"
  else
    fail "helix-ci-job-$recipe@ does not report the generated limits"
  fi
  dropin=/run/systemd/system/helix-ci-job-$recipe@$instance.service.d
  sudo mkdir -p "$dropin"
  printf '[Service]\nMemoryMax=8G\n' | sudo tee "$dropin/90-activation-mismatch.conf" >/dev/null
  sudo systemctl daemon-reload
  if submit properties --recipe "$recipe" --instance "$instance"; then
    fail "a mis-set MemoryMax on helix-ci-job-$recipe@$instance was NOT refused"
  else
    pass "a mis-set MemoryMax on helix-ci-job-$recipe@$instance is refused (neutral)"
  fi
  sudo rm -rf -- "$dropin"
  sudo systemctl daemon-reload
done

if ((${#benign[@]})); then
  printf '== 6. first benign runs\n'
  for item in "${benign[@]}"; do
    recipe=${item%%=*} dir=${item#*=}
    if out=$(helix-ci-run --tree "$dir" --recipe "$recipe"); then
      printf '%s\n' "$out" | grep -E '"(conclusion|reason|tests_ran|boot_seconds|total_seconds|memory_peak)"' | sed 's/^/      /'
      pass "benign run: $recipe on $dir"
    else
      printf '%s\n' "$out" | grep -E '"(conclusion|reason)"' | sed 's/^/      /'
      fail "benign run: $recipe on $dir"
    fi
  done
else
  printf '== 6. first benign runs: skipped (pass --benign RECIPE=DIR)\n'
fi

if ((failures)); then
  printf '\nFAIL: %d item(s) failed. Do not activate Helix CI.\n' "$failures"
  exit 1
fi
printf '\nPASS: every activation item passed.\n'
