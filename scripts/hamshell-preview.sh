#!/usr/bin/env bash
# Isolated physical candidate. Never targets the existing manual hamShell.
set -euo pipefail

app=org.helix.hamShellCandidate
object=/org/helix/hamShellCandidate
unit=helix-hamshell-preview.service
: "${XDG_RUNTIME_DIR:?Run from the graphical user session}"
runtime="$XDG_RUNTIME_DIR/helix-hamshell-preview"
config="$runtime/ghostty/config.ghostty"
palette="${XDG_CONFIG_HOME:-$HOME/.config}/helix/theme/current/ghostty.ghostty"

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

# +validate-config is an action with a different argument parser from
# the application. Validate the complete file via an isolated XDG config
# home, then launch with exactly that file. Never modify ordinary Ghostty.
render_config() (
  local ghostty staging
  ghostty=$(command -v ghostty)
  if [[ ! -r $palette ]]; then
    echo "Published Ghostty palette unavailable." >&2
    exit 1
  fi
  if [[ -L $runtime || -L $runtime/ghostty || -L $config ]]; then
    echo "Unexpected symlink in candidate configuration; refusing." >&2
    exit 1
  fi
  umask 077
  staging=$(mktemp -d "$XDG_RUNTIME_DIR/helix-hamshell-validate.XXXXXX")
  trap 'rm -rf -- "$staging"' EXIT
  mkdir -p -- "$staging/ghostty"
  {
    cat -- "$palette"
    printf '\n'
    cat <<'CONF'
class = org.helix.hamShellCandidate
gtk-single-instance = true
initial-window = false
quit-after-last-window-closed = false
async-backend = epoll
command = direct:/run/current-system/sw/bin/bash
shell-integration = bash
shell-integration-features = ssh-env
quick-terminal-position = top
quick-terminal-size = 28%,72%
quick-terminal-autohide = false
quick-terminal-keyboard-interactivity = on-demand
gtk-quick-terminal-layer = top
gtk-quick-terminal-namespace = hamshell-candidate
window-decoration = none
window-padding-x = 24
window-padding-y = 18
font-size = 16
cursor-style = block
cursor-style-blink = false
confirm-close-surface = true
CONF
  } > "$staging/ghostty/config.ghostty"
  if ! XDG_CONFIG_HOME="$staging" "$ghostty" +validate-config; then
    echo "Ghostty rejected the complete candidate configuration; no launch or reload." >&2
    exit 1
  fi
  mkdir -p -- "$runtime/ghostty"
  mv -T -- "$staging/ghostty/config.ghostty" "$config"
)

start_candidate() {
  [[ ${XDG_SESSION_TYPE:-} == wayland && ${XDG_CURRENT_DESKTOP:-} == *KDE* ]] || {
    echo "Run from a KDE Wayland session." >&2; return 1;
  }
  if ready; then echo "Candidate already ready."; return; fi
  if owned || systemctl --user is-active --quiet "$unit"; then
    echo "Candidate identity or unit already in use; refusing to attach." >&2
    return 1
  fi
  render_config
  local ghostty
  ghostty=$(command -v ghostty)
  systemd-run --user --collect --unit="$unit" \
    --property=Type=dbus --property="BusName=$app" \
    --property=TimeoutStartSec=20s --property=PartOf=graphical-session.target \
    --working-directory="$HOME" \
    --setenv="WAYLAND_DISPLAY=${WAYLAND_DISPLAY:?}" \
    --setenv="XDG_SESSION_TYPE=$XDG_SESSION_TYPE" \
    --setenv="XDG_CURRENT_DESKTOP=$XDG_CURRENT_DESKTOP" \
    --setenv="XDG_CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}" \
    "$ghostty" --config-default-files=false "--config-file=$config" || return 1
  ready || { echo "Candidate did not acquire its expected identity." >&2; return 1; }
  busctl --user call "$app" "$object" org.gtk.Actions List
}

# Serialize the candidate lifecycle, including concurrent shortcut invocations.
exec 9>>"$XDG_RUNTIME_DIR/helix-hamshell-preview.lock"
flock 9

case ${1:-} in
  start)
    start_candidate
    ;;
  summon)
    # Suitable for a shortcut: cold start then show; otherwise toggle.
    start_candidate
    activate toggle-quick-terminal
    ;;
  toggle)
    ready || { echo "Candidate not running; start it first." >&2; exit 1; }
    activate toggle-quick-terminal
    ;;
  reload)
    ready || { echo "Candidate not running." >&2; exit 1; }
    # The owner may still be running the one-off/manual preview. Do not
    # pretend to reload that process's differently located config file.
    execution=$(systemctl --user show "$unit" -p ExecStart --value)
    if [[ $execution != *"--config-file=$config "* && $execution != *"--config-file=$config;"* ]]; then
      echo "Candidate uses another configuration; save work and restart explicitly before reload." >&2
      exit 1
    fi
    render_config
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
    echo "Usage: bash scripts/hamshell-preview.sh {start|summon|toggle|reload|status|stop}" >&2
    exit 2
    ;;
esac
