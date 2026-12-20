#!/usr/bin/env bash

set -euo pipefail

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=/dev/null
source "$repo_root/scripts/release-environment.sh"

usage() {
  printf 'Usage: %s {dry-build|build|dry-activate|test|boot|switch}\n' "${0##*/}" >&2
  exit 2
}
[[ $# -eq 1 ]] || usage
case $1 in
dry-build | build | dry-activate | test | boot | switch) action=$1 ;;
*) usage ;;
esac

printf 'Configuration: %s/configuration.nix\n' "$repo_root"
printf 'Revision: %s\n' "${HELIX_CONFIGURATION_REVISION:-unknown (not a Git checkout)}"
printf 'NixOS release: %s\n' "$HELIX_SELECTED_RELEASE"
printf 'Action: %s\n' "$action"

run_build() {
  if command -v nom >/dev/null 2>&1; then
    "$@" 2>&1 | nom
  else
    "$@"
  fi
}

# Deployment guard (Operation Homecoming, 2026-12-20). Activation from a
# dirty checkout, or from one that does not contain the revision currently
# running or reviewed main, is how a regressed system gets deployed: a stale
# checkout silently drops everything merged since. An experiment may still
# bypass this deliberately with HELIX_ALLOW_EXPERIMENT=1 (see CLAUDE.md).
deployment_guard() {
  local git=(git -C "$repo_root" -c core.fsmonitor=false -c core.hooksPath=/dev/null)
  local problems=() running main_ref
  if [[ -z ${HELIX_CONFIGURATION_REVISION:-} ]]; then
    problems+=("the configuration is not a Git checkout, so its revision cannot be recorded")
  elif [[ $HELIX_CONFIGURATION_REVISION == *-dirty ]]; then
    problems+=("the checkout has uncommitted or untracked files")
  fi
  if [[ -r /run/current-system/etc/helix/configuration-revision ]]; then
    running=$(</run/current-system/etc/helix/configuration-revision)
    # Strip "-dirty" / "+experiment" markers; the commit is what matters.
    running=${running%%[-+]*}
    # Accept the running revision as an ancestor of HEAD, or a commit whose
    # tree HEAD's history contains (a squash- or rebase-merged branch).
    # Merge release branches with a merge commit to keep the first form.
    if ! "${git[@]}" merge-base --is-ancestor "$running" HEAD 2>/dev/null; then
      if ! running_tree=$("${git[@]}" rev-parse --verify --quiet "$running^{tree}"); then
        problems+=("the running system's revision $running is unknown here; fetch it or check out a branch containing it")
      elif ! grep -qxF "$running_tree" <<<"$("${git[@]}" log --format=%T HEAD)"; then
        problems+=("HEAD contains neither the running system's revision $running nor its tree")
      fi
    fi
  else
    printf 'Note: the running system records no revision (deployed before the guard); skipping that comparison.\n'
  fi
  timeout 20 "${git[@]}" fetch --quiet origin main 2>/dev/null ||
    printf 'Note: could not fetch origin/main; comparing with the last fetched copy.\n'
  if main_ref=$("${git[@]}" rev-parse --verify --quiet origin/main); then
    if ! "${git[@]}" merge-base --is-ancestor "$main_ref" HEAD; then
      problems+=("HEAD does not contain reviewed main ($main_ref); update the checkout first")
    fi
  else
    problems+=("origin/main is unknown in this checkout")
  fi
  if [[ ${#problems[@]} -eq 0 ]]; then
    return 0
  fi
  printf 'Refusing to %s:\n' "$action" >&2
  printf '  - %s\n' "${problems[@]}" >&2
  if [[ ${HELIX_ALLOW_EXPERIMENT:-} == 1 ]]; then
    printf 'HELIX_ALLOW_EXPERIMENT=1: proceeding anyway as a deliberate experiment.\n' >&2
    return 0
  fi
  printf 'For a deliberate experiment, re-run with HELIX_ALLOW_EXPERIMENT=1.\n' >&2
  exit 1
}

build_system() {
  system_closure=$(nix-build --no-out-link '<nixpkgs/nixos>' -A system \
    -I "nixos-config=$repo_root/configuration.nix")
  printf 'System closure: %s\n' "$system_closure"
}

case $action in
dry-build | build)
  run_build nixos-rebuild "$action" \
    -I "nixos-config=$repo_root/configuration.nix"
  ;;
dry-activate)
  build_system
  sudo env STC_DEBUG=1 "$system_closure/bin/switch-to-configuration" dry-activate
  ;;
test | boot | switch)
  deployment_guard
  # Build as the invoking user, so the revision recorded in the system and
  # the pinned NIX_PATH survive (sudo resets the environment), then activate
  # the exact closure that was built.
  build_system
  sudo -v
  if [[ $action != test ]]; then
    sudo nix-env --profile /nix/var/nix/profiles/system --set "$system_closure"
  fi
  # Like nixos-rebuild: run the switch as a transient system unit, so it
  # completes even if this terminal or the graphical session dies mid-switch.
  sudo systemd-run --collect --no-ask-password --pipe --quiet --service-type=exec \
    --unit=helix-switch-to-configuration -E LOCALE_ARCHIVE -E NIXOS_INSTALL_BOOTLOADER \
    "$system_closure/bin/switch-to-configuration" "$action"
  ;;
esac
