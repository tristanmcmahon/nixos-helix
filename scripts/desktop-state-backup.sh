#!/usr/bin/env bash
# Copy the user desktop state that a Helix desktop release can affect into
# ~/helix-backups/<timestamp>/ (copy only; originals are never modified), or
# restore such a backup.
#
#   desktop-state-backup.sh                 back up (default)
#   desktop-state-backup.sh --restore DIR   show what would be restored
#   desktop-state-backup.sh --restore DIR --yes
#                                           restore: first backs up the current
#                                           state, stops plasmashell, copies the
#                                           files back, starts plasmashell
#
# Covered: Plasma panels and shell, KWin and global shortcuts, colours/theme
# globals, Dolphin settings and view state, Helix panel/Plane configuration,
# user-installed panel applets and the Helix theme state. Not covered:
# application data (browser profiles, Steam, hamYak history), which a desktop
# release does not touch.
set -euo pipefail

config=${XDG_CONFIG_HOME:-$HOME/.config}
data=${XDG_DATA_HOME:-$HOME/.local/share}
state=${XDG_STATE_HOME:-$HOME/.local/state}
root=${HELIX_BACKUP_ROOT:-$HOME/helix-backups}

# Paths relative to $HOME. Missing entries are recorded, not errors.
items=(
  "${config#"$HOME"/}/plasma-org.kde.plasma.desktop-appletsrc"
  "${config#"$HOME"/}/plasmashellrc"
  "${config#"$HOME"/}/plasmarc"
  "${config#"$HOME"/}/kwinrc"
  "${config#"$HOME"/}/kwinrulesrc"
  "${config#"$HOME"/}/kglobalshortcutsrc"
  "${config#"$HOME"/}/kdeglobals"
  "${config#"$HOME"/}/powerdevilrc"
  "${config#"$HOME"/}/dolphinrc"
  "${config#"$HOME"/}/helix"
  "${data#"$HOME"/}/dolphin"
  "${data#"$HOME"/}/plasma/plasmoids"
  "${state#"$HOME"/}/helix/theme"
)

backup() {
  local dest item
  dest=$root/$(date +%Y%m%dT%H%M%S)
  mkdir -p -- "$dest"
  : >"$dest/MANIFEST"
  for item in "${items[@]}"; do
    if [[ -e $HOME/$item ]]; then
      mkdir -p -- "$dest/home/$(dirname -- "$item")"
      cp -a -- "$HOME/$item" "$dest/home/$item"
      printf 'copied  %s\n' "$item" >>"$dest/MANIFEST"
    else
      printf 'absent  %s\n' "$item" >>"$dest/MANIFEST"
    fi
  done
  {
    printf 'created %s\n' "$(date -Iseconds)"
    printf 'running %s\n' "$(readlink -f /run/current-system)"
    if [[ -r /run/current-system/etc/helix/configuration-revision ]]; then
      printf 'revision %s\n' "$(</run/current-system/etc/helix/configuration-revision)"
    fi
  } >>"$dest/MANIFEST"
  (cd "$dest/home" && find . -type f -print0 | sort -z | xargs -0 sha256sum) >"$dest/SHA256SUMS"
  printf '%s\n' "$dest"
}

restore() {
  local src=$1 apply=$2 item
  [[ -f $src/MANIFEST && -d $src/home ]] || {
    printf 'not a desktop-state backup: %s\n' "$src" >&2
    exit 1
  }
  (cd "$src/home" && sha256sum --quiet -c "$src/SHA256SUMS") || {
    printf 'backup failed its checksum verification; refusing\n' >&2
    exit 1
  }
  for item in "${items[@]}"; do
    if [[ -e $src/home/$item ]]; then
      printf 'restore %s\n' "$item"
    elif [[ -e $HOME/$item ]]; then
      printf 'keep    %s (absent from backup; left as is)\n' "$item"
    fi
  done
  if [[ $apply != yes ]]; then
    printf 'Dry run. Re-run with --yes to restore (current state is backed up first).\n'
    return
  fi
  printf 'Current state saved to %s\n' "$(backup)"
  systemctl --user stop plasma-plasmashell.service || true
  for item in "${items[@]}"; do
    [[ -e $src/home/$item ]] || continue
    rm -rf -- "${HOME:?}/$item"
    mkdir -p -- "$HOME/$(dirname -- "$item")"
    cp -a -- "$src/home/$item" "$HOME/$item"
  done
  systemctl --user start plasma-plasmashell.service
  printf 'Restored. KWin and shortcut changes apply fully after logging out and in.\n'
}

case ${1:-} in
  "") backup ;;
  --restore)
    [[ -n ${2:-} ]] || { printf 'Usage: %s [--restore DIR [--yes]]\n' "$0" >&2; exit 2; }
    restore "$2" "$([[ ${3:-} == --yes ]] && echo yes || echo no)"
    ;;
  *) printf 'Usage: %s [--restore DIR [--yes]]\n' "$0" >&2; exit 2 ;;
esac
