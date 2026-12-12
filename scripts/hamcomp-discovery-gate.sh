#!/usr/bin/env bash

set -euo pipefail

# The Nix wrapper prepends these; declaring them lets the script lint standalone.
: "${marker:?marker is not set}"
: "${freeze:?freeze is not set}"
: "${worker:?worker is not set}"
: "${uid:?uid is not set}"
: "${resolver:?resolver is not set}"
: "${gateway_prefix:?gateway_prefix is not set}"
: "${max_load:?max_load is not set}"
: "${min_memory_mib:?min_memory_mib is not set}"
: "${max_gpu_util:?max_gpu_util is not set}"
: "${max_gpu_mem:?max_gpu_mem is not set}"
: "${busy_processes[*]:?busy_processes is not set}"

# Trusted admission gate for the hamComp discovery worker.
#
# Runs as root from the immutable Nix store through ExecCondition. Exit 0
# admits the tick; any other status skips it silently (systemd treats 1-254 as
# "condition not met"). Nothing here trusts a file the worker can write.
# Variables are defined by the Nix wrapper in services/hamcomp-discovery.nix.

mode=${1:-}
case $mode in
  discovery | discovery-inference | pre-acceptance | pre-acceptance-inference) ;;
  *)
    printf 'Usage: hamcomp-discovery-gate discovery|discovery-inference\n' >&2
    exit 2
    ;;
esac

skip() {
  printf 'hamcomp gate: skipped: %s\n' "$1" >&2
  exit 1
}

# Pre-acceptance modes exist only so the attended acceptance script can run
# every other check before it installs the marker.
if [[ $mode != pre-acceptance* ]]; then
  [[ -f $marker && ! -L $marker ]] || skip "not qualified (no marker)"
  [[ $(stat -c '%u:%a' "$marker") == "0:644" || $(stat -c '%u:%a' "$marker") == "0:600" ]] ||
    skip "marker is not root-owned and non-writable"
  [[ $(<"$marker") == "$worker" ]] || skip "marker does not match this worker closure"
fi

[[ ! -e $freeze ]] || skip "change freeze or operator stop"

# Host policy: home LAN only, with the pinned resolver and no other DNS.
gateway=$(ip -4 route show default | awk '/^default/ {for (i=1;i<NF;i++) if ($i=="via") {print $(i+1); exit}}')
[[ $gateway == "$gateway_prefix"* ]] || skip "default route is not the home LAN"
mapfile -t resolvers < <(awk '$1=="nameserver" {print $2}' /etc/resolv.conf)
[[ ${#resolvers[@]} -eq 1 && ${resolvers[0]} == "$resolver" ]] || skip "unexpected resolver configuration"

# Egress containment must already be loaded; the unit also requires its service.
rules=$(nft list table inet hamcomp_discovery 2>/dev/null) || skip "egress table missing"
[[ $rules == *"meta skuid $uid"* && $rules == *drop* ]] || skip "egress table incomplete"

# Idle and resource admission.
# /proc/loadavg always has two decimals; compare in hundredths in plain bash
# (awk's variable names collide with gawk builtins such as "load").
load1=$(cut -d' ' -f1 /proc/loadavg)
[[ $load1 =~ ^[0-9]+\.[0-9]{2}$ ]] || skip "unreadable load average"
((10#${load1/./} < max_load * 100)) || skip "load $load1 too high"
available_kib=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
((available_kib >= min_memory_mib * 1024)) || skip "memory available is low"
for name in "${busy_processes[@]}"; do
  ! pgrep -x -- "$name" >/dev/null || skip "interactive program running: $name"
done

if [[ $mode == *inference ]]; then
  # Local-only, cloud-disabled Ollama, proven from the running process.
  pid=$(systemctl show -p MainPID --value ollama.service)
  [[ $pid =~ ^[1-9][0-9]*$ ]] || skip "ollama is not running"
  environment=$(tr '\0' '\n' <"/proc/$pid/environ") || skip "cannot inspect ollama"
  grep -qx 'OLLAMA_HOST=127.0.0.1:11434' <<<"$environment" || skip "ollama host is not loopback"
  grep -qx 'OLLAMA_NO_CLOUD=1' <<<"$environment" || skip "ollama cloud is not disabled"
  listeners=$(ss -Hltn 'sport = :11434' | awk '{print $4}')
  [[ -n $listeners ]] || skip "ollama is not listening"
  ! grep -qv '^127\.0\.0\.1:' <<<"$listeners" || skip "ollama is not loopback only"
  # The owner's own use of the GPU always wins. This unit's cgroup has a
  # closed device policy (PrivateDevices), which applies even to this
  # privileged command and stops nvidia-smi opening /dev/nvidia*, so the query
  # runs in its own transient unit. Its output is validated before any
  # arithmetic: an error message must never be evaluated as a variable name.
  gpu=$(systemd-run --quiet --wait --pipe --collect nvidia-smi \
    --query-gpu=utilization.gpu,memory.used --format=csv,noheader,nounits 2>&1 | head -n 1) || true
  [[ $gpu =~ ^([0-9]{1,3}),\ ([0-9]+)$ ]] || skip "cannot read GPU state (${gpu:-no output})"
  gpu_util=${BASH_REMATCH[1]}
  gpu_mem=${BASH_REMATCH[2]}
  ((gpu_util <= max_gpu_util && gpu_mem <= max_gpu_mem)) || skip "GPU in use (${gpu_util}% / ${gpu_mem} MiB)"
fi

exit 0
