# Desktop Prime

The recreational workspace captured 11 December 2026: DP-3, 3840 × 2160,
Desktop 1, nine normal windows. Captured integer geometry is canonical.
Heroic, Steam and Firefox overlap on the left in that proposed order.
Ghostty receives focus. Zed and Dolphin are minimized on recall.

- Meta+Pause: recall canonical geometry and decorations; request one launch
  for each missing normal-window identity, wait at most 30 seconds for new
  windows, then settle once. Existing windows are reused. Ambiguous matches
  are skipped. Repeated presses during launch qualification are ignored.
- Meta+ScrollLock: toggle Plane mode for currently visible managed windows
  on the canonical desktop/output. Save their original noBorder values,
  remove compositor decorations, and align Google Chat to y=1532, height=628.
  Exit Plane mode to restore decorations and normal canonical geometry.
  Google Chat's Firefox-owned toolbar remains; it is not a KWin decoration.
- Meta+Shift+R remains owned by Spectacle. Preview fails closed if either
  new shortcut is already registered.
- Missing monitor/desktop or ambiguous windows are not guessed at.
  App/client-side decoration and geometry constraints may prevent exact
  alignment. No unrelated windows are moved or closed.

Preview uses temporary systemd user launch units, one per known desktop
entry, invoked through KWin's native callDBus and launched by kioclient
in separate scopes. Missing entries are reported. Existing normal windows
are not launched again; a process running only in the background may receive
a desktop-launch request to open its window. This is not a process-level
deduplication guarantee. Google Chat launches through its existing local
desktop entry, with no hardcoded Firefox profile path.

Run scripts/workspace-recall.sh --preview; test both shortcuts; leave Plane
mode before --unload (unload removes the script and temporary unit files,
not the applications). Manual preview remains available. The packaged `helix-desktop-prime --login`
launcher runs through Plasma XDG autostart for the Helix user only, waits
15 seconds for session startup, checks shortcut availability, then requests
one recall. The existing runtime launcher units are reused. No KDE source
patch or keyboard RGB changes.

### Geometry read-back regression

The first live preview fired both shortcuts, but recall did not restore
window positions. Assign a fresh plain rectangle object through the native
KWin QJSValue-to-rectangle converter rather than mutating a returned native
rectangle wrapper. Read geometry back after settling and report each mismatch
plus totals. This is a targeted correction, not proof of runtime success.

### Qualification and login policy

The operator confirmed physical recall geometry, reversible Plane presentation
(with the Google Chat toolbar exception), and relaunch of Google Chat,
Dolphin and Spotify. The old preview retained its shortcut actions after
unloading. The loader now waits for confirmed script removal and unregisters
only HelixDesktopPrimeRecall and HelixDesktopPrimePlane before checking keys.
A session lock serializes loader invocations. Runtime reload and cold login
remain to qualify; no production activation was performed by this commit.

For deterministic startup, use Plasma's Start with an empty session setting
(System Settings → Session → Desktop Session) rather than its independent
previous-session restoration. This is not silently changed by the launcher.
With another session restorer enabled, a late-restored window could race
with the recall; the 15 second wait is not a process-level dedup guarantee.
The existing Firefox web-app launcher must be present after reinstall.

Ghostty is placed and launched as a window. Ghostty 1.4.0's window-save-state
setting is macOS-only; no supported live pane inspection/reconciliation API
was established for Linux. Preserve live terminal sessions. Do not inject
synthetic keystrokes or restart Ghostty to manufacture splits.

### Installed operations

- `helix-desktop-prime --preview`: register without automatic launch.
- `helix-desktop-prime --unload`: remove script, owned shortcuts and runtime
  launcher units; leave Plane mode first. Does not close apps.
- `helix-desktop-prime --login`: delayed registration and recall (normally
  called by Plasma at login). If already loaded, it exits without duplicating.
