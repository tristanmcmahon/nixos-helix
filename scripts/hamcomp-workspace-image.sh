#!/usr/bin/env bash

# Create hamComp's fixed-size workspace image once, on an approved host disk.
#
# The image is the hard ceiling: its ext4 filesystem cannot outgrow it, so no
# worker discipline is needed. It is sized from the space the host can spare
# above its headroom reserve (the greater of 10% of the disk or reserve_gib),
# starts at initial_gib and never exceeds max_gib. The script never resizes,
# reformats or deletes an existing image, and refuses to allocate anything
# that would eat into the headroom reserved for the owner's other data.
set -euo pipefail

: "${image:?image is not set}"
: "${host_mount:?host_mount is not set}"
: "${initial_gib:?initial_gib is not set}"
: "${margin_gib:?margin_gib is not set}"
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

mountpoint -q "$host_mount" || {
  printf 'hamcomp workspace: %s is not mounted; refusing to write to the root filesystem\n' "$host_mount" >&2
  exit 1
}

read -r total free < <(stat -f -c '%S %b %a' "$host_mount" | awk '{print $1*$2, $1*$3}')
total_gib=$((total / gib))
free_gib=$((free / gib))
percent_gib=$(((total + 10 * gib - 1) / (10 * gib)))
reserve=$((percent_gib > reserve_gib ? percent_gib : reserve_gib))
available=$((free_gib - reserve - margin_gib))
size_gib=$((available < initial_gib ? available : initial_gib))
size_gib=$((size_gib < max_gib ? size_gib : max_gib))

if ((size_gib < min_gib)); then
  printf 'hamcomp workspace: BLOCKED. %s has %s GiB free of %s; the reserve for other data is %s GiB (plus %s GiB margin).\n' \
    "$host_mount" "$free_gib" "$total_gib" "$reserve" "$margin_gib" >&2
  printf 'Free at least %s more GiB on %s to host the minimum %s GiB workspace. Nothing was written or deleted.\n' \
    "$((reserve + margin_gib + min_gib - free_gib))" "$host_mount" "$min_gib" >&2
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
