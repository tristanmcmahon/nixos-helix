#!/usr/bin/env bash

# Sourced by scripts/check.sh; shares its strict mode and validation context.
# `systemd-analyze verify` on every generated Helix CI unit, with the
# platform's drop-ins applied (review M5): systemd ignores a misspelt or
# inapplicable directive with only a warning, so any warning fails this
# check. Evaluation only; templates are verified as an instance.

printf 'Verifying the Helix CI units with systemd-analyze...\n'
helix_ci_started=$SECONDS
helix_ci_verify="$temporary_directory/helix-ci-verify"
mkdir -p "$helix_ci_verify"
nix-instantiate --eval --strict --json tests/helix-ci-units.nix |
  python3 -I -c '
import json, os, sys
target = sys.argv[1]
for name, text in json.load(sys.stdin).items():
    if name.endswith("@.service"):
        name = name[: -len("@.service")] + "@0123456789abcdef0123456789abcdef.service"
    with open(os.path.join(target, name), "w") as handle:
        handle.write(text)
' "$helix_ci_verify"
# The pinned systemd, not whatever the build host has.
helix_ci_systemd=$(nix-build --no-out-link '<nixpkgs>' -A systemd)
helix_ci_output=$(
  cd "$helix_ci_verify" &&
    SYSTEMD_LOG_LEVEL=notice "$helix_ci_systemd/bin/systemd-analyze" verify --man=no --recursive-errors=no ./* 2>&1
) || true
# Tolerated: the build host's own bus, host paths outside the check, and
# executables in unrealised store paths (nothing was built). Anything else
# (an ignored directive, an unknown key, a bad value) fails.
helix_ci_findings=$(
  grep -v -E 'Failed to put bus name|inaccessible|/nix/store/[^ ]+ is not executable|Command /nix/store/[^ ]+ is not executable|/nix/store/[^:]*: No such file or directory|Failed to prepare filename /nix/store' <<<"$helix_ci_output" |
    grep -v -E '^\s*$' || true
)
if [[ -n $helix_ci_findings ]]; then
  printf 'systemd-analyze verify reported, for the Helix CI units:\n%s\n' "$helix_ci_findings" >&2
  exit 1
fi
helix_timing "subphase=helix-ci-units seconds=$((SECONDS - helix_ci_started))"
