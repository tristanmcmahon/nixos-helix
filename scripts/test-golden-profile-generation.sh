#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=scripts/golden-profile-generation.sh
source "$root/scripts/golden-profile-generation.sh"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
ln -s -- helix-golden-1-link "$tmp/helix-golden"
[[ $(golden_profile_current_generation "$tmp/helix-golden" helix-golden) == 1 ]]
ln -sfn -- helix-golden-2-link "$tmp/helix-golden"
[[ $(golden_profile_current_generation "$tmp/helix-golden" helix-golden) == 2 ]]
ln -s -- helix-golden-next-34-link "$tmp/helix-golden-next"
[[ $(golden_profile_current_generation "$tmp/helix-golden-next" helix-golden-next) == 34 ]]
for bad in helix-golden-x-link helix-golden-2-other unrelated-2-link helix-golden-2-link-extra; do
  ln -sfn -- "$bad" "$tmp/helix-golden"
  if golden_profile_current_generation "$tmp/helix-golden" helix-golden >/dev/null 2>&1; then
    printf 'Accepted invalid profile target: %s\n' "$bad" >&2
    exit 1
  fi
done
if golden_profile_current_generation "$tmp/missing" helix-golden >/dev/null 2>&1; then
  printf 'Accepted missing named profile\n' >&2
  exit 1
fi
printf 'Golden profile generation fixtures passed.\n'
