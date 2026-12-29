#!/usr/bin/env bash

# Sourced by scripts/check.sh; shares its strict mode and validation context.

printf 'Building the complete default system closure...\n'
closure_started=$SECONDS
system_closure=$(nix-build --no-out-link '<nixpkgs/nixos>' -A system \
  -I "nixos-config=$repo_root/tests/build-configuration.nix")
helix_timing "subphase=system-closure seconds=$((SECONDS - closure_started))"

# Build only: the Helix CI guest image is never booted here. Its closure audit
# (ci/audit.py) is a dependency, so a failing audit fails this build.
printf 'Building the Helix CI guest image...\n'
ci_image_started=$SECONDS
ci_image=$(nix-build --no-out-link ci/image.nix)
grep -qF 'helix-ci image audit passed' "$ci_image/audit.txt"
helix_timing "subphase=helix-ci-image seconds=$((SECONDS - ci_image_started))"
ci_probe_image=$(nix-build --no-out-link ci/image.nix --argstr variant probe)
grep -qF 'helix-ci image audit passed' "$ci_probe_image/audit.txt"

# The effective KVM and vhost node permissions after every udev and tmpfiles
# package is applied (system/virtualisation.nix; owner decision D2).
printf 'Replaying the KVM device policy...\n'
kvm_policy_started=$SECONDS
nix-build --no-out-link tests/kvm-device-policy.nix >/dev/null
helix_timing "subphase=kvm-device-policy seconds=$((SECONDS - kvm_policy_started))"

# One evaluation of the canonical configuration supplies every other artifact.
printf 'Building inspected artifacts from the canonical configuration...\n'
artifacts_started=$SECONDS
artifacts=$(nix-build --no-out-link tests/artifacts.nix)
helix_timing "subphase=inspected-artifacts seconds=$((SECONDS - artifacts_started))"
session_data=$(readlink -f "$artifacts/session-data")
# shellcheck disable=SC2034 # Used by the sourced applications checks.
onepassword_gui=$(readlink -f "$artifacts/1password-gui")
# shellcheck disable=SC2034 # Used by the sourced applications checks.
onepassword_cli=$(readlink -f "$artifacts/1password-cli")

printf 'Checking Helix health and update command surfaces...\n'
"$system_closure/sw/bin/helix-health" --help | grep -qF -- '--check'
grep -qF 'helix-health' "$system_closure/sw/bin/helix-update"
"$system_closure/sw/bin/helix-deploy-isolated" --help | grep -qF -- '--execute'
grep -qF 'worktree add --detach' "$system_closure/sw/bin/helix-deploy-isolated"
grep -qF 'switch-to-configuration" test' "$system_closure/sw/bin/helix-deploy-isolated"
grep -qF 'nix-env --profile /nix/var/nix/profiles/system --set "$candidate"' \
  "$system_closure/sw/bin/helix-update"
# hamCade and emulation are left out of this disposable closure because their
# libretro MAME builds are expensive to compile; build-configuration.nix lists
# the overrides. Canonical hamCade enablement and launcher presence are
# asserted during the evaluation phase before this build.

printf 'Checking the bare-rebuild guard and the rollback re-exec path...\n'
bash tests/bare-rebuild-guard.sh "$system_closure"

printf 'Checking Vim and modern-bash in the built default system...\n'
./scripts/test-modern-bash.sh "$system_closure"

printf 'Checking generated display-manager sessions...\n'

find "$session_data/share" -type f -name '*.desktop' -print
grep -Rqs '^Name=Plasma' "$session_data/share/wayland-sessions"

