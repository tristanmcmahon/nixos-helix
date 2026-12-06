#!/usr/bin/env bash
# Contract tests for the runtime health gate, without inspecting live services.
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
mkdir -p "$scratch/bin"
cat > "$scratch/bin/nvidia-smi" <<'MOCK'
#!/usr/bin/env bash
[[ ${HELIX_TEST_GPU:-up} == up ]]
MOCK
cat > "$scratch/bin/mountpoint" <<'MOCK'
#!/usr/bin/env bash
[[ $* == '-q /mnt/games_nvme' ]] && [[ ${HELIX_TEST_MOUNT:-up} == up ]]
MOCK
cat > "$scratch/bin/systemctl" <<'MOCK'
#!/usr/bin/env bash
case "$*" in
  'is-active --quiet system-ok.service') exit 0 ;;
  'is-active --quiet system-down.service') exit 1 ;;
  '--user show-environment') exit 0 ;;
  '--user is-active --quiet user-ok.service') exit 0 ;;
  '--user is-active --quiet user-down.service') exit 1 ;;
  *) printf 'Unexpected mocked systemctl call: %s\n' "$*" >&2; exit 2 ;;
esac
MOCK
chmod +x "$scratch/bin/"*
export PATH="$scratch/bin:$PATH"
script="$repo_root/scripts/helix-health.sh"

# Standalone execution used to raise an unbound-variable error under set -u.
output=$(bash "$script" --check 2>&1)
[[ $output == 'Helix runtime health: PASS' ]]

# Generated configuration may prepend populated lists; preserve those values.
# shellcheck disable=SC2016
output=$(bash -c 'critical_units=(system-ok.service); critical_user_units=(user-ok.service); source "$1" --check' _ "$script" 2>&1)
[[ $output == 'Helix runtime health: PASS' ]]

# Inactive units must fail with nonzero status and never print a false PASS.
# shellcheck disable=SC2016
if output=$(bash -c 'critical_units=(system-down.service); critical_user_units=(user-down.service); source "$1" --check' _ "$script" 2>&1); then
  printf 'Health gate accepted inactive units.\n' >&2
  exit 1
fi
[[ $output == *'system-down.service is not active'* ]]
[[ $output == *'user-down.service is not active'* ]]
[[ $output == *'Helix runtime health: FAIL'* ]]
[[ $output != *'Helix runtime health: PASS'* ]]

# An unavailable GPU must fail, never disappear into normal reporting.
if output=$(HELIX_TEST_GPU=down bash "$script" --check 2>&1); then
  printf 'Health gate accepted failed NVIDIA probe.\n' >&2
  exit 1
fi
[[ $output == *'NVIDIA driver is not responding'* ]]
[[ $output == *'Helix runtime health: FAIL'* ]]

printf 'Helix runtime health gate fixtures passed.\n'
