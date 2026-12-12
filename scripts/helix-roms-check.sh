#!/usr/bin/env bash

# Read-only acceptance check for the authoritative ROM archive. It tells apart
# four conditions that all look like "an empty /mnt/infernalnexus/roms":
#   2  nothing (or a bare automount stub / wrong share) is mounted
#   4  the archive is mounted but not read-only
#   5  the archive is mounted but cannot be listed
#   3  the right share is mounted and read-only, but is empty or only holds
#      placeholders (the 2026-12-12 incident: //192.168.1.8/roms held one
#      0-byte file while the library lived in nas1/roms)
#   0  mounted from the expected source, read-only, and populated
# It never writes, never reads file contents, and never mounts anything.
set -euo pipefail

: "${rom_root:?rom_root is not set}"
: "${expected_source:?expected_source is not set}"
: "${min_platforms:?min_platforms is not set}"
: "${min_files:?min_files is not set}"

fail() {
  local code=$1
  shift
  printf 'ROM archive check FAILED (%s): %s\n' "$code" "$*" >&2
  exit "$code"
}

# Touch the path so a systemd automount can fire, then look at what is
# really mounted there (the autofs stub itself is not a cifs mount).
ls -d "$rom_root/." >/dev/null 2>&1 || true
line=$(findmnt -rn --target "$rom_root" --types cifs -o SOURCE,TARGET,OPTIONS 2>/dev/null | tail -n 1 || true)
[[ -n $line ]] || fail 2 "no CIFS mount at $rom_root (unmounted, bare automount stub, or NAS unreachable)"
read -r source target options <<<"$line"
[[ $target == "$rom_root" ]] || fail 2 "mount point is $target, not $rom_root"
[[ ${source%/} == "$expected_source" ]] ||
  fail 2 "mounted from ${source}, expected $expected_source"
case ",$options," in
*,ro,*) ;;
*) fail 4 "mount is not read-only (options: $options)" ;;
esac

listing=$(mktemp)
trap 'rm -f -- "$listing"' EXIT
find "$rom_root" -mindepth 1 -maxdepth 1 -print >"$listing" 2>/dev/null ||
  fail 5 "cannot list $rom_root"

platforms=0
while IFS= read -r entry; do
  [[ -d $entry ]] || continue
  # A platform counts only if it holds something; one probe each is enough.
  if [[ -n $(find "$entry" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null) ]]; then
    platforms=$((platforms + 1))
  fi
done <"$listing"

# Bounded file census (stops at min_files): placeholders do not satisfy it.
# `head` closes the pipe early on a large library, which kills find with
# SIGPIPE; under pipefail that must not be mistaken for a failed census.
files=$(set +o pipefail; find "$rom_root" -mindepth 2 -maxdepth 3 -type f -size +0 -print 2>/dev/null |
  head -n "$min_files" | wc -l)

if ((platforms < min_platforms || files < min_files)); then
  fail 3 "mounted from $source (read-only) but not populated: $platforms non-empty platform directories (need $min_platforms), $files non-empty files counted (need $min_files). Expect the library in a different share or path; do not conclude the NAS is down."
fi
printf 'ROM archive OK: %s from %s, read-only, %s non-empty platform directories, >= %s files\n' \
  "$rom_root" "$source" "$platforms" "$min_files"
