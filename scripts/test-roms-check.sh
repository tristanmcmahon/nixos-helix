#!/usr/bin/env bash

set -euo pipefail

# Behavioural test for helix-roms-check against a stubbed findmnt: each way a
# ROM mountpoint can look "empty" must produce its own distinct status.
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
script=$repo_root/scripts/helix-roms-check.sh

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/bin" "$work/roms"
export PATH="$work/bin:$PATH"
export rom_root=$work/roms expected_source=//192.168.1.8/nas1/roms min_platforms=2 min_files=3

stub() { # stdout of the fake findmnt (empty = nothing mounted)
  printf '#!/bin/sh\nprintf "%%s" %s\n' "$(printf '%q' "$1")" >"$work/bin/findmnt"
  chmod +x "$work/bin/findmnt"
}
status() {
  local code=0
  "$script" >/dev/null 2>&1 || code=$?
  printf '%s' "$code"
}

good="$expected_source $rom_root ro,relatime,vers=2.0"

# Unmounted / autofs stub only.
stub ""
[[ $(status) == 2 ]]
# Wrong share (the dedicated, empty one).
stub "//192.168.1.8/roms $rom_root ro,relatime"
[[ $(status) == 2 ]]
# Read-write mount of the right share.
stub "$expected_source $rom_root rw,relatime"
[[ $(status) == 4 ]]
# "ro" must be a whole option, not a substring such as "nonroot".
stub "$expected_source $rom_root rw,nonro,relatime"
[[ $(status) == 4 ]]
# Right share, read-only, but only a 0-byte placeholder.
stub "$good"
: >"$work/roms/test"
[[ $(status) == 3 ]]
# Empty platform directories do not count.
mkdir "$work/roms/N64" "$work/roms/SNES"
[[ $(status) == 3 ]]
# Platforms with only empty files still do not count.
: >"$work/roms/N64/a" && : >"$work/roms/SNES/b"
[[ $(status) == 3 ]]
# Populated library passes.
for i in 1 2; do printf x >"$work/roms/N64/g$i"; printf x >"$work/roms/SNES/h$i"; done
[[ $(status) == 0 ]]
# A large library must not trip SIGPIPE in the file census (regression: exit 141).
mkdir "$work/roms/Big"
for i in $(seq 1 3000); do printf x >"$work/roms/Big/a-long-file-name-to-fill-the-pipe-buffer-$i-xxxxxxxxxxxxxxxxxxxxxxxx"; done
[[ $(status) == 0 ]]
# Mounted but unlistable.
chmod 000 "$work/roms"
if [[ $(id -u) != 0 ]]; then
  [[ $(status) == 5 ]]
fi
chmod 755 "$work/roms"
