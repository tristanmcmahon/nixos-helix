#!/usr/bin/env bash

# Create hamComp's fixed-size workspace image once, on games_nvme.
#
# The image is the hard 20 GiB ceiling: its ext4 filesystem cannot outgrow it,
# so no worker discipline is needed. The script never resizes, reformats or
# deletes an existing image, and refuses to allocate anything that would eat
# into the headroom reserved for the owner's other data.
set -euo pipefail

: "${image:?image is not set}"
: "${nvme:?nvme is not set}"
: "${max_gib:?max_gib is not set}"
: "${min_gib:?min_gib is not set}"
: "${reserve_gib:?reserve_gib is not set}"
: "${owner:?owner is not set}"

gib=$((1024 * 1024 * 1024))

if [[ -e $image || -L $image ]]; then
  [[ -f $image && ! -L $image ]] || {
    printf 'hamcomp workspace: %s exists and is not a regular file\n' "$image" >&2
    exit 1
  }
  size=$(stat -c %s "$image")
  ((size >= min_gib * gib && size <= max_gib * gib)) || {
    printf 'hamcomp workspace: existing image size %s is outside %s..%s GiB; leaving it untouched\n' \
      "$size" "$min_gib" "$max_gib" >&2
    exit 1
  }
  exit 0
fi

mountpoint -q "$nvme" || {
  printf 'hamcomp workspace: %s is not mounted; refusing to write to the root filesystem\n' "$nvme" >&2
  exit 1
}

read -r total free < <(stat -f -c '%S %b %a' "$nvme" | awk '{print $1*$2, $1*$3}')
total_gib=$((total / gib))
free_gib=$((free / gib))
percent_gib=$(((total + 10 * gib - 1) / (10 * gib)))
reserve=$((percent_gib > reserve_gib ? percent_gib : reserve_gib))
available=$((free_gib - reserve))
size_gib=$((available < max_gib ? available : max_gib))

if ((size_gib < min_gib)); then
  printf 'hamcomp workspace: BLOCKED. games_nvme has %s GiB free of %s; the reserve for other data is %s GiB.\n' \
    "$free_gib" "$total_gib" "$reserve" >&2
  printf 'Free at least %s more GiB for a %s GiB workspace (minimum usable: %s GiB free above the reserve).\n' \
    "$((reserve + max_gib - free_gib))" "$max_gib" "$min_gib" >&2
  exit 1
fi

temporary=$image.new
rm -f -- "$temporary"
trap 'rm -f -- "$temporary"' EXIT
# Allocate for real (not sparse): the space is committed up front.
fallocate -l "${size_gib}G" "$temporary"
mkfs.ext4 -q -F -m 0 -L HAMCOMP_WS -E "root_owner=$owner" "$temporary"
sync "$temporary"
mv -- "$temporary" "$image"
trap - EXIT
printf 'hamcomp workspace: created %s GiB image at %s\n' "$size_gib" "$image"
