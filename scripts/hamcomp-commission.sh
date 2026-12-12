#!/usr/bin/env bash

# Attended commissioning of the hamComp discovery worker: the single procedure
# that contains every privileged step. Run as the owner from the checkout, once
# the dedicated DSM account exists. It never edits Git or configuration; the
# activation it performs is `nixos-rebuild test`, which does not survive a
# reboot, so promotion remains a separate reviewed change.
#
#   ./scripts/hamcomp-commission.sh [--inference]
set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
credentials=/etc/nixos/secrets/hamcomp-discovery-smb
inference=false
case ${1:-} in
"") ;;
--inference) inference=true ;;
*)
  printf 'Usage: %s [--inference]\n' "${0##*/}" >&2
  exit 2
  ;;
esac
[[ $# -le 1 ]] || exit 2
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

step "3. Temporary activation (nixos-rebuild test; reverts on reboot)"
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
# Same flow as scripts/rebuild.sh test, with the worker enabled for this
# activation only.
# shellcheck source=/dev/null
source "$repo_root/scripts/release-environment.sh"
sudo nixos-rebuild test -I "nixos-config=$temporary/configuration.nix"
helix-health --check

step "4. Fixed-size build workspace (independent of discovery)"
# Creates the 20 GiB image once if games_nvme has the headroom; otherwise it
# reports exactly how much must be freed. Discovery acceptance continues
# either way: the workspace is only needed by the build worker.
if sudo systemctl start helix-hamcomp-workspace-image.service; then
  ls /mnt/games_nvme/hamcomp >/dev/null && printf 'Workspace mounted at /mnt/games_nvme/hamcomp\n'
else
  journalctl -u helix-hamcomp-workspace-image.service -n 4 -o cat --no-pager | sed 's/^/  /'
  workspace_blocked=true
fi

step "5. Acceptance (containment proof, marker, one attended tick)"
printf 'The host must be idle: close games and emulators first.\n'
sudo hamcomp-discovery-accept

if [[ ${workspace_blocked:-false} == true ]]; then
  printf '\nWORKSPACE NOT CREATED (see above): free the stated space on games_nvme, then re-run this script.\n'
fi
printf '\nCommissioned for this boot. To make it permanent, set\n'
printf '  helix.hamcomp.workspace.enable = true;\n'
printf '  helix.hamcomp.discovery = { enable = true; inference.enable = %s; timer.enable = true; };\n' "$inference"
printf 'in configuration.nix through the normal reviewed promotion flow.\n'
