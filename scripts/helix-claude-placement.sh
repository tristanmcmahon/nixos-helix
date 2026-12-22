#!/usr/bin/env bash

# Placement rule for the `claude` launcher (profiles/development.nix), kept
# here so scripts/test-claude-placement.sh exercises the same text. It is
# decided from the whole cgroup path, because terminals nest their own scopes:
# Konsole runs each tab in .../app-org.kde.konsole-N.scope/tab(N).scope.
#
# claude_session_movable PATH succeeds when a session at PATH (a cgroup v2
# path, as in /proc/self/cgroup after "0::") should move into claude.slice:
#   - anything under the user manager's app.slice that is a scope, including
#     scopes nested inside one (terminal windows and tabs), or
#   - a login session-N.scope.
# It never moves a session that is
#   - already under claude.slice,
#   - inside a run-*.scope (a deliberate, tighter systemd-run containment), or
#   - inside a .service under app.slice (the hamLife pilot, Zed), which keeps
#     that service's own stop and limits.
claude_session_movable() {
  local cgroup=$1 unit under_app_slice='' movable=''
  local -a units
  IFS=/ read -r -a units <<<"$cgroup"
  for unit in "${units[@]}"; do
    case $unit in
      claude.slice | run-*.scope) return 1 ;;
      app.slice) under_app_slice=1 ;;
      *.service) [[ -z $under_app_slice ]] || return 1 ;;
      session-*.scope) movable=1 ;;
      *.scope) [[ -z $under_app_slice ]] || movable=1 ;;
    esac
  done
  [[ -n $movable ]]
}
