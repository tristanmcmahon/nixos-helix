#!/usr/bin/env bash
# Isolated physical candidate. Never targets the existing manual hamShell.
set -euo pipefail

app=org.helix.hamShellCandidate
object=/org/helix/hamShellCandidate
unit=helix-hamshell-preview.service

owned() {
  [[ $(busctl --user call org.freedesktop.DBus /org/freedesktop/DBus \
    org.freedesktop.DBus NameHasOwner s "$app") == "b true" ]]
}
ready() {
  systemctl --user is-active --quiet "$unit" && owned
}
activate() {
  busctl --user call "$app" "$object" org.gtk.Actions Activate \
    'sava{sv}' "$1" 0 0
}

case ${1:-} in
  start)
    [[ ${XDG_SESSION_TYPE:-} == wayland && ${XDG_CURRENT_DESKTOP:-} == *KDE* ]] || {
      echo "Run from a KDE Wayland session." >&2; exit 1;
    }
    if ready; then echo "Candidate already ready."; exit 0; fi
    if owned; then echo "Candidate identity already owned; refusing to attach." >&2; exit 1; fi
    palette="${XDG_CONFIG_HOME:-$HOME/.config}/helix/theme/current/ghostty.ghostty"
    if [[ ! -r $palette ]]; then
      echo "Published Ghostty palette unavailable; candidate not started." >&2; exit 1
    fi
    ghostty=$(command -v ghostty)
    args=(
      --config-default-files=false
      "--config-file=$palette"
      "--class=$app"
      --gtk-single-instance=true
      --initial-window=false
      --quit-after-last-window-closed=false
      --async-backend=epoll
      --command=direct:/run/current-system/sw/bin/bash
      --shell-integration=bash
      --shell-integration-features=ssh-env
      --quick-terminal-position=top
      "--quick-terminal-size=28%,72%"
      --quick-terminal-autohide=false
      --quick-terminal-keyboard-interactivity=on-demand
      --gtk-quick-terminal-layer=top
      --gtk-quick-terminal-namespace=hamshell-candidate
      --window-decoration=none
      --window-padding-x=24
      --window-padding-y=18
      --font-size=16
      --cursor-style=block
      --cursor-style-blink=false
      --confirm-close-surface=true
    )
    "$ghostty" +validate-config "${args[@]}"
    systemd-run --user --collect --unit="$unit" \
      --property=Type=dbus --property="BusName=$app" \
      --property=TimeoutStartSec=20s --property=PartOf=graphical-session.target \
      --working-directory="$HOME" \
      --setenv="WAYLAND_DISPLAY=${WAYLAND_DISPLAY:?}" \
      --setenv="XDG_SESSION_TYPE=$XDG_SESSION_TYPE" \
      --setenv="XDG_CURRENT_DESKTOP=$XDG_CURRENT_DESKTOP" \
      --setenv="XDG_CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}" \
      "$ghostty" "${args[@]}"
    ready || { echo "Candidate did not acquire its expected identity." >&2; exit 1; }
    busctl --user call "$app" "$object" org.gtk.Actions List
    ;;
  toggle)
    ready || { echo "Candidate not running; start it first." >&2; exit 1; }
    activate toggle-quick-terminal
    ;;
  reload)
    ready || { echo "Candidate not running." >&2; exit 1; }
    systemctl --user kill --kill-whom=main --signal=SIGUSR2 "$unit"
    ;;
  status)
    if ready; then
      echo "Candidate running: $app"
      systemctl --user show "$unit" -p MainPID -p ActiveState -p SubState
      busctl --user call "$app" "$object" org.gtk.Actions List
    else
      echo "Candidate not ready." >&2; exit 1
    fi
    ;;
  stop)
    # Explicit operation; ends the candidate PTY and its processes.
    systemctl --user stop "$unit"
    ;;
  *)
    echo "Usage: bash scripts/hamshell-preview.sh {start|toggle|reload|status|stop}" >&2
    exit 2
    ;;
esac
