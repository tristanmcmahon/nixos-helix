#!/usr/bin/env bash

set -uo pipefail

# system/commands.nix prepends these lists from helix.health; declaring them
# here keeps any prepended values and lets the script run standalone.
declare -a critical_units=("${critical_units[@]}") critical_user_units=("${critical_user_units[@]}")

usage() {
  printf 'Usage: helix-health [--check|--help]\n'
}

runtime_check() {
  local failed=0

  fail() {
    printf 'FAIL: %s\n' "$*" >&2
    failed=1
  }

  if ! command -v nvidia-smi >/dev/null 2>&1 || ! nvidia-smi -L >/dev/null 2>&1; then
    fail 'NVIDIA driver is not responding'
  fi

  if ! mountpoint -q /mnt/games_nvme; then
    fail 'GAMES_NVME is not mounted at /mnt/games_nvme'
  fi

  # critical_units and critical_user_units are generated from
  # helix.health in system/commands.nix.
  local unit
  for unit in "${critical_units[@]}"; do
    if [[ $unit == helix-resource-arbiter.service ]]; then
      case $(cat /run/helix-resources/status 2>/dev/null) in
        idle|gaming) ;;
        *) fail "resource arbiter is not in a stable state" ;;
      esac
    fi
    if [[ $unit == ollama.service && -f /run/helix-resources/gaming &&
      -r /run/helix-resources/status && $(</run/helix-resources/status) == gaming ]] &&
      systemctl is-active --quiet helix-resource-arbiter.service &&
      [[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]; then
      continue
    fi
    systemctl is-active --quiet "$unit" 2>/dev/null || fail "$unit is not active"
  done

  if ((${#critical_user_units[@]})) && systemctl --user show-environment >/dev/null 2>&1; then
    for unit in "${critical_user_units[@]}"; do
      systemctl --user is-active --quiet "$unit" 2>/dev/null || fail "$unit is not active"
    done
  fi

  if ((failed)); then
    printf 'Helix runtime health: FAIL\n' >&2
    return 1
  fi

  printf 'Helix runtime health: PASS\n'
}

case ${1:-} in
  --check)
    [[ $# -eq 1 ]] || { usage >&2; exit 2; }
    runtime_check
    exit $?
    ;;
  --help|-h)
    usage
    exit 0
    ;;
  "")
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac

heading() { printf '\n%s\n' "$1"; }
status_word() {
  if [[ $1 == ollama.service && -r /run/helix-resources/status &&
    $(</run/helix-resources/status) == gaming ]] &&
    systemctl is-active --quiet helix-resource-arbiter.service &&
    [[ $(systemctl show -p ActiveState --value "$1") == inactive ]]; then
    printf 'yielded to gaming'
    return
  fi
  if systemctl is-active --quiet "$1" 2>/dev/null; then printf 'up'; else printf 'DOWN'; fi
}

printf 'Helix health — %s\n' "$(date --iso-8601=seconds)"
printf 'NixOS: %s | kernel: %s\n' "$(nixos-version 2>/dev/null || printf unknown)" "$(uname -r)"
profile=$(readlink -f /nix/var/nix/profiles/system 2>/dev/null || printf unknown)
generation=$(nix-env --profile /nix/var/nix/profiles/system --list-generations 2>/dev/null |
  awk '$0 ~ /current/ { print $1 }' || true)
generation=${generation:-unknown}
printf 'System: generation %s (%s)\n' "$generation" "$profile"

heading 'Graphics'
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,driver_version,temperature.gpu,utilization.gpu,memory.used,memory.total \
    --format=csv,noheader 2>/dev/null || printf 'WARNING: NVIDIA driver is present but GPU status failed.\n'
else
  printf 'WARNING: nvidia-smi is unavailable.\n'
fi

heading 'Memory and storage'
free -h | sed -n '1,2p'
swapon --show --output=NAME,TYPE,SIZE,USED,PRIO 2>/dev/null || true
df -h -l --output=target,size,used,avail,pcent 2>/dev/null | awk '!seen[$0]++'

heading 'Services'
failed=$(systemctl --failed --no-legend --plain 2>/dev/null || true)
failed_count=$(grep -c . <<<"$failed" || true)
printf 'Failed system units: %s\n' "$failed_count"
[[ -z $failed ]] || printf '%s\n' "$failed"
if systemctl --user show-environment >/dev/null 2>&1; then
  user_failed=$(systemctl --user --failed --no-legend --plain 2>/dev/null || true)
  printf 'Failed user units: %s\n' "$(grep -c . <<<"$user_failed" || true)"
  [[ -z $user_failed ]] || printf '%s\n' "$user_failed"
else
  printf 'Failed user units: unavailable outside a user session\n'
fi
printf 'OpenClaw %s | gateway: %s\n' "$(openclaw --version 2>/dev/null || printf unknown)" \
  "$(systemctl --user is-active openclaw-gateway.service 2>/dev/null || printf unavailable)"
for unit in "${critical_units[@]}"; do
  printf '%-39s %s\n' "${unit%.service}" "$(status_word "$unit")"
done

heading 'Recovery readiness'
# Informational only, per docs/survivability-contract.md's recovery-readiness
# plane: a degraded or unconfigured golden baseline must never show up as a
# workstation health failure, so its exit status is deliberately ignored here.
if command -v helix-golden-recovery-status >/dev/null 2>&1; then
  helix-golden-recovery-status || true
else
  printf 'golden recovery reporting is not installed on this generation\n'
fi

heading 'Nixpkgs'
# Nixpkgs is pinned in the repository's nixpkgs.json; nix.nixPath exposes the
# pinned tree that built this system.
if nixpkgs=$(nix-instantiate --find-file nixpkgs 2>/dev/null) && [[ -r $nixpkgs/.git-revision ]]; then
  printf 'pinned revision: %s\n' "$(<"$nixpkgs/.git-revision")"
else
  printf 'WARNING: the pinned Nixpkgs is not on NIX_PATH.\n'
fi
