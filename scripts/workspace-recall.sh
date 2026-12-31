#!/usr/bin/env bash
# Desktop Prime: runtime-only KWin script and launch units; packaged login entry.
set -euo pipefail
case ${1:-} in
  --help|-h)
    printf 'Usage: %s {--preview|--preview-hamyak|--login|--unload}\n' "$0"
    exit 0
    ;;
esac
if [[ -n ${HELIX_WORKSPACE_SCRIPT:-} ]]; then
  source_script=$HELIX_WORKSPACE_SCRIPT
else
  root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
  source_script=$root/config/workspace/recall.js
fi
tag=helix-workspace-recall-preview
runtime=${XDG_RUNTIME_DIR:?XDG_RUNTIME_DIR required}/systemd/user
dbus=(busctl --user call org.kde.KWin /Scripting org.kde.kwin.Scripting)
keys=(heroic steam firefox hamtunes signal google-chat zed dolphin ghostty)
remove_units() {
  local key
  for key in "${keys[@]}" spotify hamyak signal google-chat; do
    rm -f -- "$runtime/helix-prime-preview-$key.service"
  done
  rm -f -- "$runtime"/helix-gaze-launch-*.service
  systemctl --user daemon-reload
}
# KGlobalAccel retains registrations after KWin unloads a script.
# Remove only our action IDs, never an arbitrary binding.
clear_shortcuts() {
  local action
  for action in HelixDesktopPrimeRecall HelixDesktopPrimePlane HelixNamedPlaneGaze HelixNamedPlaneGames HelixNamedPlanePrime; do
    busctl --user call org.kde.kglobalaccel /kglobalaccel \
      org.kde.KGlobalAccel unregister ss kwin "$action" >/dev/null
  done
}
unload_script() {
  local state _attempt
  state=$("${dbus[@]}" isScriptLoaded s "$tag")
  if [[ $state == 'b true' ]]; then
    "${dbus[@]}" unloadScript s "$tag" >/dev/null
  elif [[ $state != 'b false' ]]; then
    return 1
  fi
  for _attempt in {1..20}; do
    if [[ $("${dbus[@]}" isScriptLoaded s "$tag") == 'b false' ]]; then
      clear_shortcuts
      return
    fi
    sleep 0.1
  done
  printf 'Desktop Prime script did not unload; leaving registrations intact.\n' >&2
  return 1
}
login=false
hamyak=false
case ${1:-} in
  --unload) ;;
  --preview) ;;
  --preview-hamyak) hamyak=true ;;
  --login)
    [[ $(id -un) == "${HELIX_WORKSPACE_USER:-tristan}" ]] || exit 0
    [[ ${XDG_CURRENT_DESKTOP:-} == *KDE* ]] || exit 0
    login=true
    # Let Plasma and any independently configured startup apps settle.
    sleep 15
    ;;
  *) printf 'Usage: %s {--preview|--preview-hamyak|--login|--unload}\n' "$0" >&2; exit 2 ;;
esac
mkdir -p -- "$runtime"
exec 9>"$XDG_RUNTIME_DIR/helix-desktop-prime.lock"
flock -x 9
if [[ $1 == --unload ]]; then
  unload_script
  remove_units
  exit 0
fi
state=$("${dbus[@]}" isScriptLoaded s "$tag")
if [[ $state == 'b true' ]]; then
  if [[ $login == true ]]; then exit 0; fi
  printf 'Already loaded. Unload before replacing it (leave Plane mode first).\n' >&2
  exit 1
elif [[ $state != 'b false' ]]; then
  printf 'Could not establish KWin script state.\n' >&2
  exit 1
fi
clear_shortcuts
remove_units
panel_file=${XDG_CONFIG_HOME:-$HOME/.config}/helix/panel.json
panel_inset=""
if [[ -f $panel_file ]]; then
  panel_inset=$(jq -er 'if .output=="DP-3" and (.width==1920 or .width==1921) and (.topInset|type=="number" and .>=20 and .<=100 and floor==.) then .topInset else error("invalid panel reservation") end' "$panel_file")
fi
# Optional local composition. Validate before embedding data in KWin code.
gaze_file=${HELIX_GAZE_LAYOUT:-${XDG_CONFIG_HOME:-$HOME/.config}/helix/gaze.json}
gaze_json=""
if [[ -f $gaze_file && -n $panel_inset ]]; then
  # 1-4 slots; each names a lattice cell (default: its position) and may be
  # optional (absent window = empty cell). Cells must be distinct. An optional
  # "launch" names a desktop entry (file name only) that opens the slot's window
  # when Gaze is selected and it is missing.
  gaze_json=$(jq -ce 'def ident: type=="object" and (.app|type=="string" and length>0) and (((.caption // "")|type=="string") and ((.resourceName // "")|type=="string")) and (((.caption // "")|length>0) or ((.resourceName // "")|length>0));
    def launch: (.launch // "")|type=="string" and (length==0 or test("^[A-Za-z0-9][A-Za-z0-9._-]{0,120}[.]desktop$"));
    if type=="object" and (.slots|type=="array" and length>=1 and length<=4 and all(.[]; ident and launch and ((.cell // 0)|type=="number" and .>=0 and .<=3 and floor==.) and ((.optional // false)|type=="boolean")))
      and ([.slots|to_entries[]|(.value.cell // .key)]|length==(unique|length))
    then {slots:[.slots|to_entries[]|(.value+{cell:(.value.cell // .key)})|{app,caption,resourceName,cell,optional:(.optional // false),launch:(.launch // "")}]}
    else error("invalid Gaze layout") end' "$gaze_file")
fi
# Games is an optional exact local binding to the hamCade ES-DE frontend.
games_file=${HELIX_GAMES_LAYOUT:-${XDG_CONFIG_HOME:-$HOME/.config}/helix/games.json}
games_json=""
if [[ -f $games_file && -n $panel_inset ]]; then
  games_json=$(jq -ce 'if type=="object" and (.hamcade|type=="object" and (.app|type=="string" and length>0) and (((.caption // "")|type=="string") and ((.resourceName // "")|type=="string")) and (((.caption // "")|length>0) or ((.resourceName // "")|length>0))) then {hamcade:(.hamcade|{app,caption,resourceName})} else error("invalid Games layout") end' "$games_file")
fi
# Match QKeySequence Meta+Num: MetaModifier | KeypadModifier | digit.
# Fail closed on any conflict or unsupported registry query.
# Games (Meta+Num+3) is always registered: Steam and Heroic need no local
# binding; games.json only adds the hamCade identity.
shortcut_keys=(0x31 0x30 0x33)
if [[ -n $gaze_json ]]; then shortcut_keys+=(0x32); fi
for key in "${shortcut_keys[@]}"; do
  if [[ $(busctl --user call org.kde.kglobalaccel /kglobalaccel \
    org.kde.KGlobalAccel globalShortcutAvailable '(ai)s' \
    4 "$((key | 0x10000000 | 0x20000000))" 0 0 0 "") != 'b true' ]]; then
    printf 'Desktop Prime shortcut occupied or unavailable: %s\n' "$key" >&2
    exit 1
  fi
done
if command -v kioclient >/dev/null; then
  launcher=$(command -v kioclient)
elif command -v kioclient6 >/dev/null; then
  launcher=$(command -v kioclient6)
else
  printf 'KDE kioclient not found; no preview loaded.\n' >&2
  exit 1
fi
runner=$(command -v systemd-run)
declare -A entries=(
  [heroic]='com.heroicgameslauncher.hgl.desktop heroic.desktop'
  [steam]='steam.desktop'
  [firefox]='firefox.desktop'
  [hamtunes]='com.hamology.hamTunes.desktop'
  [hamyak]='org.helix.hamYak.desktop'
  [signal]='signal.desktop signal-desktop.desktop'
  [google-chat]='firefox.webapp-5c7fd9c2-aa82-4517-b09d-9267515e6561.desktop'
  [zed]='dev.zed.Zed.desktop zed.desktop'
  [dolphin]='org.kde.dolphin.desktop'
  [ghostty]='com.mitchellh.ghostty.desktop'
)
IFS=: read -r -a data_dirs <<< "${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
data_dirs=("${XDG_DATA_HOME:-$HOME/.local/share}" "${data_dirs[@]}" /run/current-system/sw/share)
find_entry() {
  local name dir
  # Intentional word splitting: a short static list of desktop-file aliases.
  for name in $1; do
    for dir in "${data_dirs[@]}"; do
      if [[ -f $dir/applications/$name ]]; then
        printf '%s\n' "$dir/applications/$name"
        return 0
      fi
    done
  done
  return 1
}
# Preview explicitly opts in. Packaged login only selects the combined
# slot if the operator has commissioned it and the launcher still exists.
if [[ $login == true && -f ${XDG_CONFIG_HOME:-$HOME/.config}/helix/desktop-prime-hamyak ]]; then
  if find_entry "${entries[hamyak]}" >/dev/null; then
    hamyak=true
  else
    printf 'hamYak launcher absent; retaining standalone messaging slots.\n' >&2
  fi
fi
if [[ $hamyak == true ]]; then
  if ! find_entry "${entries[hamyak]}" >/dev/null; then
    printf 'hamYak desktop entry missing; register it before preview.\n' >&2
    exit 1
  fi
  keys=(heroic steam firefox hamtunes hamyak zed dolphin ghostty)
fi
unit_arg() {
  local value=$1
  [[ $value != *$'\n'* ]] || return 1
  value=${value//\\/\\\\}
  value=${value//\"/\\\"}
  value=${value//%/%%}
  value=${value//\$/\$\$}
  printf '"%s"' "$value"
}
loaded=false
success=false
generated_script=""
cleanup() {
  if [[ -n $generated_script ]]; then rm -f -- "$generated_script"; fi
  if [[ $success != true ]]; then
    if [[ $loaded == true ]]; then unload_script || return; fi
    remove_units
  fi
}
trap cleanup EXIT
for key in "${keys[@]}"; do
  if ! entry=$(find_entry "${entries[$key]}"); then
    printf 'Missing desktop entry: %s (launch will be unavailable)\n' "$key" >&2
    continue
  fi
  printf '%-13s %s\n' "$key" "$entry"
  # Separate scope: applications must outlive the short launch service.
  {
    printf '[Unit]\nDescription=Desktop Prime preview launcher (%s)\n[Service]\nType=oneshot\nTimeoutStartSec=30\nExecStart=' "$key"
    unit_arg "$runner"
    printf ' --user --scope --quiet --collect -- '
    unit_arg "$launcher"
    printf ' exec '
    unit_arg "$entry"
    printf '\n'
  } > "$runtime/helix-prime-preview-$key.service"
done
# Gaze launchers: one unit per distinct desktop entry named by a slot's "launch".
# The KWin script receives only the unit name, never a path.
if [[ -n $gaze_json ]]; then
  mapfile -t gaze_entries < <(jq -r '[.slots[].launch|select(length>0)]|unique[]' <<<"$gaze_json")
  n=0
  for name in "${gaze_entries[@]}"; do
    unit=helix-gaze-launch-$n.service
    n=$((n + 1))
    if ! entry=$(find_entry "$name"); then
      printf 'Missing Gaze desktop entry: %s (its windows will not be launched)\n' "$name" >&2
      continue
    fi
    printf 'gaze launch  %s\n' "$entry"
    {
      printf '[Unit]\nDescription=Gaze launcher (%s)\n[Service]\nType=oneshot\nTimeoutStartSec=30\nExecStart=' "$name"
      unit_arg "$runner"
      printf ' --user --scope --quiet --collect -- '
      unit_arg "$launcher"
      printf ' exec '
      unit_arg "$entry"
      printf '\n'
    } > "$runtime/$unit"
    gaze_json=$(jq -c --arg e "$name" --arg u "$unit" '.slots |= map(if .launch==$e then .launchUnit=$u else . end)' <<<"$gaze_json")
  done
  gaze_json=$(jq -c '.slots |= map(del(.launch))' <<<"$gaze_json")
fi
systemctl --user daemon-reload
if [[ $login == true || $hamyak == true || -n $gaze_json || -n $panel_inset || -n $games_json ]]; then
  generated_script=$(mktemp "$XDG_RUNTIME_DIR/helix-prime-login.XXXXXX.js")
  {
    if [[ $login == true ]]; then printf 'const desktopPrimeLogin = true;\n'; fi
    if [[ $hamyak == true ]]; then printf 'const desktopPrimeHamYak = true;\n'; fi
    if [[ -n $panel_inset ]]; then printf 'const helixPanelInset = %s;\n' "$panel_inset"; fi
    if [[ -n $gaze_json ]]; then printf 'const helixGazeConfig = %s;\n' "$gaze_json"; fi
    if [[ -n $games_json ]]; then printf 'const helixGamesConfig = %s;\n' "$games_json"; fi
    cat "$source_script"
  } > "$generated_script"
  source_script=$generated_script
fi
reply=$("${dbus[@]}" loadScript ss "$source_script" "$tag")
if [[ ! $reply =~ ^i\ ([0-9]+)$ ]]; then
  printf 'Load failed: %s\n' "$reply" >&2
  exit 1
fi
loaded=true
busctl --user call org.kde.KWin "/Scripting/Script${BASH_REMATCH[1]}" org.kde.kwin.Script run
success=true
printf 'Desktop Prime loaded. Meta+Num+1: recall; Meta+Num+0: Plane mode.\n'
if [[ -n $gaze_json ]]; then printf 'Gaze configured. Meta+Num+2: select Gaze.\n'; fi

printf 'Meta+Num+3: select Games (Steam/Heroic%s).\n' "${games_json:+/hamCade}"
