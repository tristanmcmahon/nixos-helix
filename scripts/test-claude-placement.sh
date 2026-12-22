#!/usr/bin/env bash
set -euo pipefail

# Path cases for the `claude` launcher's placement rule (owner decision 5).
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=scripts/helix-claude-placement.sh
source "$repo_root/scripts/helix-claude-placement.sh"

manager=/user.slice/user-1000.slice/user@1000.service
failures=0
expect() {
  local want=$1 path=$2 got=stay
  if claude_session_movable "$path"; then
    got=move
  fi
  if [[ $got != "$want" ]]; then
    printf 'claude placement: %s expected %s, got %s\n' "$path" "$want" "$got" >&2
    failures=$((failures + 1))
  fi
}

# Terminal and login scopes move.
expect move "$manager/app.slice/app-ghostty-surface-transient-4242.scope"
expect move "$manager/app.slice/app-org.kde.konsole-1615817.scope/tab(1615827).scope"
expect move "$manager/app.slice/app-org.kde.konsole-1615817.scope"
expect move /user.slice/user-1000.slice/session-3.scope
# A deliberate systemd-run scope is never escaped, at any depth.
expect stay "$manager/app.slice/run-p123456-i123457.scope"
expect stay "$manager/app.slice/app-ghostty-surface-transient-4242.scope/run-p123456-i123457.scope"
expect stay "$manager/app.slice/app-org.kde.konsole-1615817.scope/tab(1615827).scope/run-p987-i988.scope"
# Services keep their own stop and limits.
expect stay "$manager/app.slice/hamlife-pilot.service"
expect stay "$manager/app.slice/app-dev.zed.Zed@x.service"
expect stay "$manager/app.slice/app-dev.zed.Zed@x.service/tab(1).scope"
expect stay "$manager/session.slice/plasma-plasmashell.service"
# Already contained.
expect stay "$manager/claude.slice/claude-1114254.scope"
expect stay "$manager/claude.slice/claude-1114254.scope/run-p1-i2.scope"
# Nothing to decide from.
expect stay "$manager/init.scope"
expect stay /system.slice/sshd.service
expect stay ''

if ((failures)); then
  exit 1
fi
printf 'claude placement: all path cases passed\n'
