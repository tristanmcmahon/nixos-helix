#!/usr/bin/env bash
# Read-only: the compositor's own view of every dock window (Plasma panels): where each is actually placed.
# This is the rendered containment geometry, which Plasma's configuration properties do not guarantee.
set -Eeuo pipefail
: "${XDG_RUNTIME_DIR:?XDG_RUNTIME_DIR required}"
tmp=$(mktemp "$XDG_RUNTIME_DIR/helix-panel-geometry.XXXXXXXX.js")
tag=$(basename "$tmp" .js)
marker="HELIX_PANELGEO_$tag:"
since=$(date '+%Y-%m-%d %H:%M:%S')
dbus=(busctl --user call org.kde.KWin /Scripting org.kde.kwin.Scripting)
loaded=false
# Invoked indirectly by the EXIT trap.
# shellcheck disable=SC2329
cleanup() {
  if [[ $loaded == true ]]; then
    "${dbus[@]}" unloadScript s "$tag" >/dev/null || true
  fi
  rm -f -- "$tmp"
}
trap cleanup EXIT
printf 'const marker = "%s";\n' "$marker" > "$tmp"
cat >> "$tmp" <<'JS'
function rect(g) {
    return {x:g.x, y:g.y, width:g.width, height:g.height};
}
const output = workspace.screens.find(s => String(s.name) === "DP-3");
const docks = workspace.windowList().filter(w => w.dock);
console.warn(marker + JSON.stringify({
    output: output ? {name:String(output.name), geometry:rect(output.geometry)} : null,
    docks: docks.map(w => ({app:String(w.resourceClass), caption:String(w.caption),
        geometry:rect(w.frameGeometry), output:w.output ? String(w.output.name) : null}))
}));
JS
reply=$("${dbus[@]}" loadScript ss "$tmp" "$tag")
[[ $reply =~ ^i\ ([0-9]+)$ ]] || { printf 'Panel geometry script load failed: %s\n' "$reply" >&2; exit 1; }
loaded=true
busctl --user call org.kde.KWin "/Scripting/Script${BASH_REMATCH[1]}" org.kde.kwin.Script run >/dev/null
for _attempt in {1..30}; do
  logs=$(journalctl --user -b --since "$since" --no-pager -o cat 2>/dev/null || true)
  line=$(printf '%s\n' "$logs" | grep -F "$marker" | tail -n 1 || true)
  if [[ -z $line ]]; then
    logs=$(journalctl -b "_UID=$(id -u)" --since "$since" --no-pager -o cat 2>/dev/null || true)
    line=$(printf '%s\n' "$logs" | grep -F "$marker" | tail -n 1 || true)
  fi
  if [[ -n $line ]]; then
    printf '%s\n' "${line#*"$marker"}"
    exit 0
  fi
  sleep .2
done
printf 'Panel geometry not found in the KWin journal; nothing was changed.\n' >&2
exit 1
