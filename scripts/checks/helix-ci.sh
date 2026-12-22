#!/usr/bin/env bash

# Sourced by scripts/check.sh (--full); shares its strict mode and context.
# `systemd-analyze verify` on every generated Helix CI unit (review M5):
# systemd ignores a misspelt or inapplicable directive with only a warning,
# so any warning fails this check. Templates are verified as an instance.

printf 'Verifying the Helix CI units with systemd-analyze...\n'
helix_ci_started=$SECONDS
helix_ci_units=$(nix-build --no-out-link tests/helix-ci-units.nix)
helix_ci_verify="$temporary_directory/helix-ci-verify"
mkdir -p "$helix_ci_verify"
helix_ci_instance=0123456789abcdef0123456789abcdef
for helix_ci_unit in "$helix_ci_units"/*; do
  helix_ci_name=${helix_ci_unit##*/}
  if [[ $helix_ci_name == *@.service ]]; then
    helix_ci_name=${helix_ci_name%@.service}@$helix_ci_instance.service
  fi
  cp -- "$(readlink -f "$helix_ci_unit")" "$helix_ci_verify/$helix_ci_name"
done
helix_ci_output=$(
  cd "$helix_ci_verify" &&
    SYSTEMD_LOG_LEVEL=notice systemd-analyze verify --man=no --recursive-errors=no ./* 2>&1
) || {
  printf '%s\n' "$helix_ci_output" >&2
  exit 1
}
# Lines about the build host's own bus or missing host paths are not about
# these units; anything else (an ignored directive, an unknown key, a
# missing executable) fails.
helix_ci_findings=$(grep -v -E 'Failed to put bus name|inaccessible' <<<"$helix_ci_output" || true)
if [[ -n $helix_ci_findings ]]; then
  printf 'systemd-analyze verify reported, for the Helix CI units:\n%s\n' "$helix_ci_findings" >&2
  exit 1
fi
helix_timing "subphase=helix-ci-units seconds=$((SECONDS - helix_ci_started))"
