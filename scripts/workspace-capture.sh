#!/usr/bin/env bash
# Read-only live Desktop Prime capture; no recall or window mutations.
set -Eeuo pipefail
all=false
case "${1:-}" in
  "") ;;
  --all) all=true ;;
  *) printf 'Usage: %s [--all]\n' "$0" >&2; exit 2 ;;
esac
: "${XDG_RUNTIME_DIR:?XDG_RUNTIME_DIR required}"
tmp=$(mktemp "$XDG_RUNTIME_DIR/helix-prime-capture.XXXXXXXX.js")
tag=$(basename "$tmp" .js)
marker="HELIX_CAPTURE_$tag:"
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
printf 'const marker = "%s";\nconst captureAll = %s;\n' "$marker" "$all" > "$tmp"
cat >> "$tmp" <<'JS'
const apps = [
  "com.heroicgameslauncher.hgl", "steam", "firefox",
  "com.hamology.hamTunes", "org.helix.hamYak", "signal",
  "firefox.webapp-5c7fd9c2-aa82-4517-b09d-9267515e6561",
  "dev.zed.Zed", "org.kde.dolphin", "com.mitchellh.ghostty"
];
function rect(g) {
    return {x:g.x, y:g.y, width:g.width, height:g.height};
}
const output = workspace.screens.find(s => String(s.name) === "DP-3");
const windows = workspace.windowList().filter(w => w.normalWindow &&
    (captureAll || apps.some(a => a.toLowerCase() === String(w.resourceClass).toLowerCase())));
const capture = {
    output: output ? {name:String(output.name), geometry:rect(output.geometry)} : null,
    desktop: String(workspace.currentDesktop.name),
    windows: windows.map(w => {
        const record = {
            app:String(w.resourceClass), geometry:rect(w.frameGeometry),
            output:w.output ? String(w.output.name) : null,
            desktops:w.desktops.map(d => String(d.name)),
            onAllDesktops:w.onAllDesktops,
            minimized:w.minimized, noBorder:w.noBorder
        };
        // KWin does not support object spread. Private captions remain opt-in.
        if (captureAll) {
            record.caption = String(w.caption);
            record.resourceName = String(w.resourceName);
        }
        return record;
    })
};
console.warn(marker + JSON.stringify(capture));
JS
reply=$("${dbus[@]}" loadScript ss "$tmp" "$tag")
[[ $reply =~ ^i\ ([0-9]+)$ ]] || { printf 'Capture script load failed: %s\n' "$reply" >&2; exit 1; }
loaded=true
busctl --user call org.kde.KWin "/Scripting/Script${BASH_REMATCH[1]}" org.kde.kwin.Script run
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
printf 'Capture output not found in KWin journal; no layout changes made.\n' >&2
exit 1
