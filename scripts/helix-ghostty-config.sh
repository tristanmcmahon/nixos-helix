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
#
# A `set -e`-triggered abort from inside this function does not run a RETURN
# trap (confirmed directly: an ERR trap fires in that case, a RETURN trap
# does not), so cleanup is explicit at each step rather than trap-based.
# `mv -f` onto an existing destination replaces it via rename(2) even when
# the destination is a symlink -- it replaces the symlink itself, never
# follows it to write through to the link's target. A destination that is
# unexpectedly a directory is refused outright: `mv` would otherwise move
# the temp file *into* that directory instead of replacing it, silently.
atomic_install() {
  local src=$1 dst=$2 tmp
  if [[ -d $dst ]]; then
    printf 'Refusing to replace a directory with a file: %s\n' "$dst" >&2
    return 1
  fi
  tmp=$(mktemp "$(dirname -- "$dst")/.$(basename -- "$dst").XXXXXXXX")
  cp "$src" "$tmp" || { rm -f -- "$tmp"; return 1; }
  cmp -s "$src" "$tmp" || { rm -f -- "$tmp"; return 1; }
  chmod 0644 "$tmp" || { rm -f -- "$tmp"; return 1; }
  mv -f -- "$tmp" "$dst" || { rm -f -- "$tmp"; return 1; }
}

# A directory at the destination is never backed up as though it were a
# prior config; atomic_install's own guard below reports it clearly instead.
if [[ -e $destination && ! -d $destination ]] && ! cmp -s "$source" "$destination"; then
  if [[ ! -e "$destination.pre-nixos" ]]; then
    atomic_install "$destination" "$destination.pre-nixos"
  fi
fi

atomic_install "$source" "$destination"

if [[ ! -e $profile ]]; then
  atomic_install "$profiles_dir/main.ghostty" "$profile"
fi
