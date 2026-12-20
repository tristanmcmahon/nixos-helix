#!/usr/bin/env bash

# Attended commissioning of the hamComp discovery worker: the single procedure
# that contains every privileged step. Run as the owner from the checkout, once
# the dedicated DSM account exists. One session covers: credentials, the
# corrected ROM mount, the build workspace and discovery acceptance. It never
# edits Git or configuration. Without --promote the activation is
# `nixos-rebuild test` (gone after a reboot); with --promote it deploys the
# committed configuration permanently with `nixos-rebuild switch` and re-binds
# the qualification marker to that exact closure.
#
#   ./scripts/hamcomp-commission.sh [--inference] [--promote]
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
credentials=/etc/nixos/secrets/hamcomp-discovery-smb
inference=false
promote=false
for argument in "$@"; do
  case $argument in
  --inference) inference=true ;;
  --promote) promote=true ;;
  *)
    printf 'Usage: %s [--inference] [--promote]\n' "${0##*/}" >&2
    printf '  --promote  deploy the committed configuration permanently (nixos-rebuild switch)\n' >&2
    printf '             instead of a temporary test activation, then re-run acceptance\n' >&2
    exit 2
    ;;
  esac
done
[[ $(id -u) != 0 ]] || {
  printf 'Run as your normal user; the script calls sudo only where needed.\n' >&2
  exit 2
}

step() { printf '\n== %s\n' "$1"; }

step "1. Preflight (read-only)"
for path in /mnt/infernalnexus/nas1 /etc/nixos; do
  [[ -d $path ]] || {
    printf 'Missing %s\n' "$path" >&2
    exit 1
  }
done
if [[ -n $(git -C "$repo_root" status --porcelain --untracked-files=no) ]]; then
  printf 'Commission from a clean checkout so the tested system matches a commit.\n' >&2
  exit 1
fi
printf 'Commit under test: %s\n' "$(git -C "$repo_root" rev-parse HEAD)"
sudo -v

step "2. Credentials for the dedicated DSM account"
if sudo test -e "$credentials"; then
  printf '%s already exists; keeping it.\n' "$credentials"
else
  printf 'DSM account hamcomp-discovery password (not echoed): '
  read -rs password
  printf '\n'
  [[ -n $password && $password != *$'\n'* ]] || {
    printf 'Empty or multi-line password.\n' >&2
    exit 1
  }
  sudo install -d -m 0700 -o root -g root "$(dirname "$credentials")"
  # The password travels only through stdin, never a command line.
  printf 'username=hamcomp-discovery\npassword=%s\n' "$password" |
    sudo sh -c 'umask 077; cat > "$1.new" && mv -f "$1.new" "$1"' _ "$credentials"
  unset password
  sudo chmod 0600 "$credentials"
fi

step "3. NAS containment of the dedicated account"
# Idempotent, account-specific deny entries on Infernalnexus (see
# scripts/hamcomp-nas-contain.sh). The owner's SSH key and DSM administrator
# rights suffice; no data or other user's permissions are touched. The matrix
# then proves, with the real credentials, positive access to the designated
# subtree and no read access anywhere else.
ssh -o BatchMode=yes infernalnexus 'bash -s apply' <"$repo_root/scripts/hamcomp-nas-contain.sh"
sudo "$repo_root/scripts/hamcomp-nas-access-matrix.sh" /tmp/hamcomp-nas-access-matrix.log ||
  {
    printf 'Containment is not proven (see /tmp/hamcomp-nas-access-matrix.log); stopping before acceptance.\n' >&2
    exit 1
  }

if $promote; then
  step "4. Permanent deployment (nixos-rebuild switch of the committed configuration)"
  # The committed configuration already enables the worker, workspace and timer;
  # nothing is generated. Acceptance below re-binds the marker to the exact
  # closure that was just deployed.
  # rebuild.sh records the revision and refuses a dirty or stale checkout.
  "$repo_root/scripts/rebuild.sh" switch
  helix-health --check
else
  step "4. Temporary activation (nixos-rebuild test; reverts on reboot)"
  temporary=$(mktemp -d)
  trap 'rm -rf -- "$temporary"' EXIT
  cat >"$temporary/configuration.nix" <<NIX
{
  imports = [ ${repo_root}/configuration.nix ];
  helix.hamcomp.workspace.enable = true;
  helix.hamcomp.discovery = {
    enable = true;
    inference.enable = ${inference};
  };
}
NIX
  # shellcheck source=/dev/null
  source "$repo_root/scripts/release-environment.sh"
  # Build as the owner so the checkout revision (with a "+hamcomp-test"
  # suffix: this is not the committed configuration) is recorded, then
  # activate exactly that closure; sudo would drop the environment.
  candidate=$(HELIX_CONFIGURATION_REVISION="${HELIX_CONFIGURATION_REVISION:-unknown}+hamcomp-test" \
    nix-build --no-out-link '<nixpkgs/nixos>' -A system \
    -I "nixos-config=$temporary/configuration.nix")
  sudo systemd-run --collect --no-ask-password --pipe --quiet --service-type=exec \
    --unit=helix-switch-to-configuration "$candidate/bin/switch-to-configuration" test
  helix-health --check
fi

step "5. ROM archive physical qualification (read-only)"
# The corrected mount takes effect when the old one is released: switching a
# live CIFS mount to another source needs it unmounted first. The ROM share is
# read-only and idle here, so stopping the mount unit is safe; the automount
# re-establishes it from the new declaration on next access.
roms_status=PASS
if ! helix-roms-check; then
  printf 'Retrying after releasing the previous ROM mount...\n'
  sudo systemctl stop mnt-infernalnexus-roms.mount || true
  helix-roms-check || roms_status=FAIL
fi
# hamComp's own, independent view: the exact ROM the reviewed sm64ex recipe
# needs (US, sha1 9bef1128...). One 8 MiB read; a full library scan is slow and
# not needed here.
hamcomp_repo=${HAMCOMP_REPO:-$HOME/Projects/hamComp}
if [[ -d $hamcomp_repo/hamcomp ]]; then
  PYTHONPATH=$hamcomp_repo python3 - <<'PY' || roms_status=FAIL
from pathlib import Path
from hamcomp import inputs
rom = next(Path("/mnt/infernalnexus/roms/N64").glob("Super_Mario_64_(U)*"), None)
if rom is None:
    raise SystemExit("Super Mario 64 (U) not found in the N64 directory")
inputs.normalized_rom(rom, expected_sha1=inputs.SM64_US_SHA1, size=inputs.SM64_US_SIZE)
print(f"Mario recognised: {rom.name} matches the reviewed recipe ROM (sha1 {inputs.SM64_US_SHA1})")
PY
fi

step "6. Fixed-size build workspace (independent of discovery)"
# Created once, sized from the space the host can spare above its headroom
# reserve; otherwise it reports exactly how much must be freed and writes
# nothing. Discovery acceptance continues either way.
workspace_status=PASS
if sudo systemctl start helix-hamcomp-workspace-image.service; then
  ls /mnt/hamcomp-workspace >/dev/null && printf 'Workspace mounted at /mnt/hamcomp-workspace\n'
  PYTHONPATH=$hamcomp_repo python3 -m hamcomp storage-check || workspace_status=FAIL
else
  journalctl -u helix-hamcomp-workspace-image.service -n 4 -o cat --no-pager | sed 's/^/  /'
  workspace_status=BLOCKED
fi

step "7. Discovery acceptance (containment proof, marker, one attended tick)"
printf 'The host must be idle: close games and emulators first.\n'
sudo hamcomp-discovery-accept

printf '\nSummary: ROM archive %s; build workspace %s; discovery accepted.\n' "$roms_status" "$workspace_status"
[[ $workspace_status == BLOCKED ]] && printf 'Workspace needs space freed (see step 5); re-run this script afterwards.\n'
if $promote; then
  printf '\nDeployed permanently. Scheduled operation:\n'
  systemctl list-timers 'hamcomp-discovery*' --no-pager || true
else
  printf '\nCommissioned for this boot only. To make it permanent, deploy the committed\n'
  printf 'configuration with: %s --promote\n' "$0"
fi
[[ $roms_status == PASS && $workspace_status != FAIL ]]
