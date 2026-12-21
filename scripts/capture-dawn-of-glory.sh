#!/usr/bin/env bash
# Dawn Of Glory — operator-accepted desktop appearance, 2026-12-21 NZDT.
# Capture only. No activation, theme change, restart, checkout or push.
# Run in the accepted Plasma session. Keep the private backup on Helix.
set -Eeuo pipefail
umask 077

scripts=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=${1:-$HOME/Projects/nixos-helix}
config=${XDG_CONFIG_HOME:-$HOME/.config}
data=${XDG_DATA_HOME:-$HOME/.local/share}
root=${HELIX_BACKUP_ROOT:-$HOME/helix-backups}
dest=$root/Dawn\ Of\ Glory
mkdir -p -- "$root"
if ! mkdir -- "$dest"; then
  printf 'Refusing to overwrite the named checkpoint: %s\n' "$dest" >&2
  exit 1
fi
touch "$dest/INCOMPLETE"
trap 'if [[ -f $dest/INCOMPLETE ]]; then printf "Incomplete capture retained at %s\n" "$dest" >&2; fi' EXIT

# Use the existing restore-compatible desktop-state backup.
backup=$(HELIX_BACKUP_ROOT="$dest/desktop" bash "$scripts/desktop-state-backup.sh")
(cd "$backup/home" && sha256sum --quiet -c "$backup/SHA256SUMS")
printf 'Desktop backup: %s\n' "$backup"

# Additional appearance-only files not covered by the desktop restore helper.
# Keep original paths and symlinks; separately materialise the active palette
# and user desktop themes so the colours/artwork survive Nix store cleanup.
mkdir -- "$dest/appearance"
copy_path() {
  local path=$1 target
  if [[ -e $path || -L $path ]]; then
    target="$dest/appearance/${path#/}"
    mkdir -p -- "$(dirname -- "$target")"
    cp -a -- "$path" "$target"
  fi
}
for path in "$data/plasma/desktoptheme" \
  "$config/gtk-3.0/settings.ini" "$config/gtk-4.0/settings.ini" \
  "$data/applications/com.hamology.hamTunes.desktop" \
  "$data/applications/org.helix.hamYak.desktop"; do
  copy_path "$path"
done
if [[ -d $config/helix/theme/current ]]; then
  cp -aL -- "$config/helix/theme/current" "$dest/published-palette"
else
  printf 'Published Helix palette not found; refusing to certify a full capture.\n' >&2
  exit 1
fi
if [[ -d $data/plasma/desktoptheme ]]; then
  cp -aL -- "$data/plasma/desktoptheme" "$dest/resolved-desktopthemes"
fi

# Browser UI styles only; no cookies, sessions, saved logins or whole profiles.
# Include each normal Firefox profile's chrome directory and only the
# userChrome enablement preference, if present.
shopt -s nullglob
declare -A seen=()
for base in "$HOME/.mozilla/firefox" "$config/mozilla/firefox" "$data/mozilla/firefox"; do
  for profile in "$base"/*; do
    [[ -f $profile/prefs.js ]] || continue
    canonical=$(realpath -- "$profile")
    [[ -z ${seen[$canonical]+x} ]] || continue
    seen[$canonical]=1
    copy_path "$profile/chrome"
    printf '%s\n' "$profile" >> "$dest/firefox-profiles.txt"
    grep -H -F 'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets",' \
      "$profile/prefs.js" >> "$dest/firefox-style-preference.txt" || true
  done
done
if [[ ! -s $dest/firefox-profiles.txt ]]; then
  printf 'Warning: no standard Firefox profiles found. Check custom profile locations.\n' >&2
fi

{
  printf 'Name: Dawn Of Glory\nCaptured: %s\n' "$(date -Iseconds)"
  printf 'Running system: %s\n' "$(readlink -f /run/current-system)"
  if [[ -r /run/current-system/etc/helix/configuration-revision ]]; then
    printf 'Deployed revision: %s\n' "$(</run/current-system/etc/helix/configuration-revision)"
  fi
  printf 'Active palette: %s\n' "$(readlink -f "$config/helix/theme/current")"
  for checkout in "$repo" "$(dirname -- "$repo")/hamTunes" "$(dirname -- "$repo")/hamYak"; do
    if git -C "$checkout" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
      printf '\nCheckout: %s\nHEAD: %s\n' "$checkout" "$(git -C "$checkout" rev-parse HEAD)"
      git -C "$checkout" status --short
    fi
  done
  for app in hamTunes hamYak; do
    executable=$(command -v "$app" || true)
    [[ -z $executable ]] || printf '%s executable: %s\n' "$app" "$(readlink -f "$executable")"
  done
} > "$dest/CHECKPOINT.txt"

# Evidence only. A capture failure must be visible, but must not discard the
# copied configuration; the live scripts do not change window geometry.
if bash "$scripts/panel-geometry.sh" > "$dest/panel-geometry.json" 2>"$dest/panel-geometry.log"; then
  printf 'Panel geometry captured.\n'
else
  printf 'Warning: live panel capture unavailable; see panel-geometry.log.\n' >&2
fi
if sed '/\.\.\.(captureAll ?/d' "$scripts/workspace-capture.sh" | bash > "$dest/workspace-geometry.json" 2>"$dest/workspace-geometry.log"; then
  printf 'Workspace geometry captured.\n'
else
  printf 'Warning: live workspace capture unavailable; see workspace-geometry.log.\n' >&2
fi
# Record symlink destinations as well as file hashes.
(
  cd "$dest"
  find . -type l -printf '%p -> %l\n' | LC_ALL=C sort > SYMLINKS
  find . -type f ! -path './SHA256SUMS' ! -path './INCOMPLETE' -print0 |
    LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS
  sha256sum --quiet -c SHA256SUMS
)
rm -- "$dest/INCOMPLETE"
printf '\nDawn Of Glory: backup copied and checksums verified.\n%s\n' "$dest"
printf 'No running desktop settings were changed.\n'
