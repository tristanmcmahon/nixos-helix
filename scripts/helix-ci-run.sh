#!/usr/bin/env bash
# helix-ci-run --tree DIR --recipe NAME [--rev REV]
#
# Run one Helix CI recipe on a commit of a local repository (increment 2).
# The pack is built as the invoking user, never root, in a bounded transient
# scope (review B2, H2); root only copies the bytes into the spool and starts
# the fetch and dispatch units (helix-ci-submit). The candidate tree is never
# checked out, built or executed on the host.
set -euo pipefail

usage() {
  printf 'Usage: %s --tree DIR --recipe NAME [--rev REV]\n' "${0##*/}" >&2
  exit 2
}

tree='' recipe='' rev=HEAD
while (($#)); do
  case $1 in
    --tree) tree=${2:-}; shift 2 || usage ;;
    --recipe) recipe=${2:-}; shift 2 || usage ;;
    --rev) rev=${2:-}; shift 2 || usage ;;
    *) usage ;;
  esac
done
[[ -n $tree && -n $recipe ]] || usage
[[ $recipe =~ ^[a-z0-9][a-z0-9-]{0,63}$ ]] || usage
if ((EUID == 0)); then
  printf 'helix-ci-run: run as yourself, not root; only the submit step uses sudo.\n' >&2
  exit 2
fi
if [[ -e /run/helix-resources/gaming ]]; then
  printf 'helix-ci-run: a game is running; try again later.\n' >&2
  exit 75
fi

work=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/helix-ci-run.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
printf 'helix-ci-run: packing %s (%s) in a bounded scope...\n' "$tree" "$rev" >&2
facts=$(
  systemd-run --user --scope --quiet --collect \
    -p MemoryMax=1G -p MemorySwapMax=0 -p RuntimeMaxSec=120 -p TasksMax=64 -p CPUWeight=20 \
    -- @python@ -I @pack@ --tree "$tree" --rev "$rev" --out "$work/input.raw"
)
sha=$(@python@ -I -c 'import json, sys; print(json.loads(sys.argv[1])["sha"])' "$facts")
printf 'helix-ci-run: commit %s; submitting (sudo)...\n' "$sha" >&2
# The redirect is deliberate: the input is opened as the invoking user, so
# root never opens a path the caller chose.
# shellcheck disable=SC2024
sudo helix-ci-submit job --recipe "$recipe" --sha "$sha" < "$work/input.raw"
