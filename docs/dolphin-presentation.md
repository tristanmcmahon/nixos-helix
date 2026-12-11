# Belligerent Simplicity — Dolphin

Normal operation should be simple enough to be almost insulting. Expert
operation remains native Dolphin. This is not a colour redesign.

## Interaction contract

- Every new desktop window starts Normal: Places/Devices on the left;
  back, forward, up, editable location and search; Details as default.
  Native file operations, tabs, context menus and compact status/progress
  feedback remain.
- Ctrl+Shift+F12 toggles Expert for the current window. View > Expert Mode
  is available when the menu bar is visible. The native shortcut is
  configurable in Dolphin.
- Expert reveals the menu bar, original configured toolbar, information
  and terminal docks where available. Folder tree, split view, previews,
  sorting, settings, and the full status bar remain accessible through
  native controls. Panel choices are remembered within the window.
  Returning to Normal hides advanced docks without closing tabs,
  split views or running terminal programs.
- Both modes inherit the current Helix palette. No font, palette, widget
  engine, file-manager identity or association changes. Removing toolbar
  membership does not disable shared native actions.

## Ownership and qualification

The package replaces the Plasma optional Dolphin with a narrow upstream
source patch qualified against the pinned KDE Gear 26.08.3. It does not
replace the native file manager or its APIs. Patch-context drift fails
the package build. The first run adopts Details, editable URL and compact
status defaults through native settings, recording
[Helix] BelligerentSimplicityDefaults in dolphinrc. Existing per-folder
settings remain intact; later manual preferences are valid. KDE may
migrate older XMLGUI toolbar files at the resource version change.
Expert restores the resulting configured toolbar. The native compact
status area is retained for progress; full status is a native option.
An existing split is not destroyed. Native shortcuts can temporarily
show extra controls; toggling mode reapplies its layout.

## Preview without activation

In a detached worktree, run:

```bash
./scripts/dev-shell.sh --run 'nix-build -o dolphin-preview-result -E "let pkgs = import (import ./nixpkgs.nix) {}; in import ./packages/helix-dolphin.nix { inherit pkgs; }"'
```

Run the candidate in an isolated session with scratch configuration:

```bash
(
  set -euo pipefail
  candidate=$(readlink -f dolphin-preview-result)
  test -x "$candidate/bin/dolphin"
  scratch=$(mktemp -d)
  trap 'rm -rf -- "$scratch"' EXIT
  mkdir -p "$scratch"/{home,config,data,state,cache}
  mkdir -p "$scratch/home"/{Documents,Downloads,Projects}
  printf '%s\n' 'Preview sample' > "$scratch/home/README.txt"
  if [[ -r ${XDG_CONFIG_HOME:-$HOME/.config}/kdeglobals ]]; then
    cp -- "${XDG_CONFIG_HOME:-$HOME/.config}/kdeglobals" "$scratch/config/"
  fi
  HOME="$scratch/home" XDG_CONFIG_HOME="$scratch/config" \
    XDG_DATA_HOME="$scratch/data" XDG_STATE_HOME="$scratch/state" \
    XDG_CACHE_HOME="$scratch/cache" \
    dbus-run-session -- "$candidate/bin/dolphin" --new-window "$scratch/home"
)
```

Check cold Normal, sidebar, path completion, Details columns, selection,
context menus, repeated toggles including with terminal focus, expert
toolbar restoration, multiple windows and tabs, active splits, running
terminal commands, transfers, copy/move/trash/undo, device access and error
feedback. Use scratch files for destructive operations. Test copied existing
Dolphin configuration as well as clean defaults, and Fern plus another
civilised palette. Verify the default file manager resolves to the patched
binary on attended activation. No merge or activation before coordinated
acceptance. The previous system generation restores the package; one-time
mutable user defaults are not automatically reverted.

### First-tab startup regression (11 December 2026)

The first compiled candidate crashed in activeViewChanged ->
KUrlNavigator::setUrlEditable during first-tab insertion. The pinned
DolphinTabWidget::currentTabChanged emits activeViewChanged before calling
connectNavigators; urlNavigator() returns the not-yet-connected pointer.
Remove the added activeViewChanged override entirely and retain native
EditableUrl initialization and per-tab visual-state restoration. Explicit
mode transitions only touch a connected navigator. Requalify cold startup,
opening/switching/closing tabs, split view and repeated mode transitions.
The portal diagnostics from the private bus were not the crashing frame.
