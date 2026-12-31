#!/usr/bin/env bash
# Retire user-installed copies of the Helix panel applets so the
# system-provided versions (desktop/plasmoids.nix) take effect. A copy in
# ~/.local/share/plasma/plasmoids shadows the system one, so without this a
# rebuild never reaches the panel. Copies are moved, never deleted, into
# ~/.local/state/helix/plasmoid-user-copies/<timestamp>/ and --restore puts
# them back. The panel layout (appletsrc) is not touched: applets are
# referenced by Id, which is unchanged.
set -euo pipefail

ids=(org.alienrobot.hamstatus org.alienrobot.helixactivity org.alienrobot.helixtasks org.alienrobot.helixknob)
user_dir=${XDG_DATA_HOME:-$HOME/.local/share}/plasma/plasmoids
state_dir=${XDG_STATE_HOME:-$HOME/.local/state}/helix/plasmoid-user-copies

usage() {
  printf 'Usage: %s {--dry-run|--apply|--restore DIR}\n' "${0##*/}" >&2
  exit 2
}

system_copy() {
  local dir
  IFS=: read -r -a dirs <<< "${XDG_DATA_DIRS:-}"
  for dir in "${dirs[@]}"; do
    [[ $dir == "${XDG_DATA_HOME:-$HOME/.local/share}" ]] && continue
    if [[ -r $dir/plasma/plasmoids/$1/metadata.json ]]; then
      printf '%s\n' "$dir/plasma/plasmoids/$1"
      return 0
    fi
  done
  return 1
}

case ${1:-} in
  --dry-run | --apply) mode=$1 ;;
  --restore)
    [[ -n ${2:-} && -d $2 ]] || usage
    mkdir -p -- "$user_dir"
    for id in "${ids[@]}"; do
      if [[ -d $2/$id ]]; then
        if [[ -e $user_dir/$id ]]; then
          printf 'refusing: %s already exists\n' "$user_dir/$id" >&2
          exit 1
        fi
        mv -- "$2/$id" "$user_dir/$id"
        printf 'restored %s\n' "$id"
      fi
    done
    printf 'Restart the panel: systemctl --user restart plasma-plasmashell.service\n'
    exit 0
    ;;
  *) usage ;;
esac

# Refuse unless every applet that has a user copy also has a system copy:
# retiring a copy with no replacement would leave a broken panel slot.
plan=()
for id in "${ids[@]}"; do
  [[ -d $user_dir/$id ]] || continue
  if ! system=$(system_copy "$id"); then
    printf 'refusing: no system-provided %s in XDG_DATA_DIRS (deploy the release first, then log in again)\n' "$id" >&2
    exit 1
  fi
  printf '%-30s user copy %s -> retire (system: %s)\n' "$id" "$user_dir/$id" "$system"
  plan+=("$id")
done
if [[ ${#plan[@]} -eq 0 ]]; then
  printf 'No user copies; the system-provided applets are already in effect.\n'
  exit 0
fi
if [[ $mode == --dry-run ]]; then
  printf 'Dry run only. Re-run with --apply.\n'
  exit 0
fi
dest=$state_dir/$(date +%Y%m%dT%H%M%S)
mkdir -p -- "$dest"
for id in "${plan[@]}"; do
  mv -- "$user_dir/$id" "$dest/$id"
done
printf 'Moved %d user copies to %s\n' "${#plan[@]}" "$dest"
printf 'Restart the panel: systemctl --user restart plasma-plasmashell.service\n'
printf 'Undo: %s --restore %s\n' "$0" "$dest"
