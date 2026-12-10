#!/usr/bin/env bash
# desktop/ghostty.nix prepends HELIX_GHOSTTY_SOURCE and
# HELIX_GHOSTTY_PROFILES_DIR; the user service sets HOME/XDG_CONFIG_HOME.
set -euo pipefail
# shellcheck disable=SC2154
source=${HELIX_GHOSTTY_SOURCE:?}
profiles_dir=${HELIX_GHOSTTY_PROFILES_DIR:?}
config_dir="${XDG_CONFIG_HOME:?}/ghostty"
destination="$config_dir/config.ghostty"
profile="$config_dir/profile.ghostty"

mkdir -p "$config_dir"

# Write beside the destination (guaranteeing the same filesystem) and verify
# the copy before replacing anything live. Operation Zokor's disk exhaustion
# hit this exact writer using a direct `install` onto the destination, which
# left a confirmed 0-byte config.ghostty when the write failed partway
# through -- the destination was truncated before the failure was even
# detected. Writing to a temporary name first means a failed or interrupted
# write never touches the file Ghostty actually reads.
atomic_install() {
  local src=$1 dst=$2 tmp
  tmp=$(mktemp "$(dirname -- "$dst")/.$(basename -- "$dst").XXXXXXXX")
  cp "$src" "$tmp"
  cmp -s "$src" "$tmp"
  chmod 0644 "$tmp"
  mv -f -- "$tmp" "$dst"
}

if [[ -e $destination ]] && ! cmp -s "$source" "$destination"; then
  if [[ ! -e "$destination.pre-nixos" ]]; then
    atomic_install "$destination" "$destination.pre-nixos"
  fi
fi

atomic_install "$source" "$destination"

if [[ ! -e $profile ]]; then
  atomic_install "$profiles_dir/main.ghostty" "$profile"
fi
