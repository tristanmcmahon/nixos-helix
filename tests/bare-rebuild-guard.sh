#!/usr/bin/env bash
# The bare-rebuild guard (services/maintenance.nix) must refuse to build a
# system while leaving the documented rollback path working:
# `nixos-rebuild switch --rollback` first re-executes the nixos-rebuild built
# from <nixos-config> (config.system.build.nixos-rebuild). Uses the built
# system's own nix.conf nix-path and nixos-rebuild; never activates anything.
set -euo pipefail
system_closure=${1:?usage: bare-rebuild-guard.sh SYSTEM_CLOSURE}

nix_path=$(sed -n 's/^nix-path = //p' "$system_closure/etc/nix/nix.conf" | tr ' ' ':')
[[ $nix_path == *nixos-config=*-helix-bare-rebuild-guard.nix* ]] || {
  printf 'guard missing from nix.conf nix-path: %s\n' "$nix_path" >&2
  exit 1
}
grep -qF "${nix_path%%:*}" "$system_closure/etc/set-environment"

# 1. The re-exec evaluation used by --rollback succeeds.
NIX_PATH=$nix_path nix-instantiate '<nixpkgs/nixos>' -A config.system.build.nixos-rebuild >/dev/null

# 2. Building a system is refused with the Helix explanation.
if out=$(NIX_PATH=$nix_path nix-instantiate '<nixpkgs/nixos>' -A system 2>&1); then
  printf 'bare system evaluation unexpectedly succeeded\n' >&2
  exit 1
fi
grep -qF 'Helix: a bare' <<<"$out"

# 3. The real tool: dry-build passes its re-exec and stops at the guard.
if out=$(env -u NIXOS_CONFIG NIX_PATH="$nix_path" \
  "$system_closure/sw/bin/nixos-rebuild" dry-build 2>&1); then
  printf 'bare nixos-rebuild dry-build unexpectedly succeeded\n' >&2
  exit 1
fi
grep -qF 'Helix: a bare' <<<"$out" || {
  printf '%s\n' "$out" >&2
  exit 1
}
printf 'bare-rebuild guard: refuses systems; rollback re-exec evaluates\n'
