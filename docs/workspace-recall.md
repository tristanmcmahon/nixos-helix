# Desktop Prime

The recreational workspace recaptured 12 December 2026: DP-3, 3840 × 2160,
Desktop 1, nine canonical window slots. Captured integer geometry is canonical.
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
plus totals. Subsequent attended recall and cold-boot qualification passed.

### Qualification and login policy

The operator confirmed physical recall geometry, reversible Plane presentation
(with the Google Chat toolbar exception), and relaunch of Google Chat,
Dolphin and Spotify. The old preview retained its shortcut actions after
unloading. The loader now waits for confirmed script removal and unregisters
only HelixDesktopPrimeRecall and HelixDesktopPrimePlane before checking keys.
A session lock serializes loader invocations. Runtime reload and the
combined hamTunes layout's cold boot passed the attended qualification below.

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

### hamTunes music slot

The revised music rectangle on DP-3 (x=1919, y=856, width=1921,
height=676) is now assigned to the native hamTunes application ID
`com.hamology.hamTunes`. Recall uses its existing user-local desktop
entry `com.hamology.hamTunes.desktop`, registered by the independent hamTunes
checkout. The old Spotify preview launch unit is removed on reload. No
Spotify application is uninstalled or closed by this change.

To qualify without rebuilding the system, leave Plane mode, unload the
current Desktop Prime script, then run this checkout's
`scripts/workspace-recall.sh --preview`. Start hamTunes manually with its
remembered key, close or move the old Spotify window, press Meta+Pause, and
verify the hamTunes geometry in KWin's read-back report. Test reversible
Plane mode. The user-local desktop entry currently requests a terminal;
automatic missing-window launch and cold-login behavior passed the attended
qualification below. The temporary autostart entry must be removed before
production deployment.

### 12 December recapture

The read-only `scripts/workspace-capture.sh` utility returned the operator-adjusted geometry with all canonical windows present and decorated. Ghostty is now 1919,0,1921,856; hamTunes 1919,856,1921,676; Signal 1919,1532,1023,628; Google Chat 2942,1529,898,631. All other canonical geometry and minimized states remain unchanged. Plane still aligns Google Chat to y=1532, height=628.

Two additional Ghostty windows at 1520,766,800,628 were observed but are not canonical slots. When multiple Ghostty windows exist, select the unique exact canonical frame on the expected output and desktop; otherwise skip ambiguous matches without launching a replacement. This deliberately does not guess which terminal to restore if it has moved and multiple candidates exist. Live qualification of the updated recall passed.

### Attended qualification — 2026-12-12

The combined #171/#174 candidate (aba64a7) passed CI and two consecutive
live automatic hamTunes launches, each reporting 9 aligned, 0 failed.
One actual reboot using a temporary user XDG autostart entry then requested
hamTunes, Signal, Google Chat and Dolphin and again reported 9 aligned,
0 failed. Appearance Authority selected Rosewood and passed all managed
checks; the Ghostty Ember override remained intact. No failed system or
user units were reported. The golden closure and GC root were valid; the
privileged ESP check remains part of the deployment gate.

The permanent packaged autostart entry has not itself been exercised on a
subsequent login. Remove the temporary qualification entry before deploying
and use the next normal login to verify the packaged entry. No extra reboot
is required for promotion. Do not claim independent session-restorer race
elimination or untested application rendering.

### hamYak combined messaging slot — opt-in commissioning

Candidate preserves all other slots, replaces Signal and Google Chat with the single exact app ID org.helix.hamYak at (1919,1532,1921,628). Eight canonical windows. Register the hamYak package from its independent checkout (`bash scripts/register-desktop.sh`), close the dev instance normally, launch the registered package, and verify encrypted history after a restart. Leave Plane mode, unload current script, run this branch's `bash scripts/workspace-recall.sh --preview-hamyak`. Close or move standalone messaging windows yourself; the loader never kills them. Meta+Pause should report eight aligned, zero failed; test Plane and missing-window relaunch. Existing `--preview` remains legacy. The packaged login loader uses the combined slot only if the operator creates ~/.config/helix/desktop-prime-hamyak after acceptance and the desktop entry exists. Remove marker and unload/reload to return to legacy. No reboot needed for preview; permanent use requires normal isolated deployment of this branch after qualification. No changes to application state, recovery, or other slots.

### 13 December recapture — exact combined alignment

Attended capture confirms org.helix.hamYak at (1920,1532,1920,628), DP-3 3840x2160 Desktop 1, with decorations. Firefox is already 1920 wide. Ghostty and hamTunes retain the previous x=1919 width=1921 geometry, as do the minimized Zed and Dolphin; Heroic and Steam are 1919 wide. Normalize the combined mode only to exact 1920px halves: all left applications x=0 and width=1920, all right applications x=1920 and width=1920; Ghostty y=0 h=856, hamTunes y=856 h=676, hamYak y=1532 h=628. Zed/Dolphin remain minimized and full-height. This gives shared boundaries at x=1920, y=856, y=1532 and outer edges at x=3840, y=2160 with no gaps or overlap between adjacent slots. Legacy fallback remains the previous layout. The exact prior Ghostty frame can identify the canonical terminal during migration, even with the second minimized terminal present; ambiguity still fails closed. The capture has two Firefox normal windows at identical geometry, so close the extra window manually before qualification. The minimized 1Password and noncanonical Ghostty are not assigned new slots. Combined-mode geometry verification uses 0.01px tolerance to detect fractional or one-pixel drift, reports ambiguous visible matches even in Plane mode, and remains subject to KWin/client constraints. Eight-slot recall and six visible-slot Plane read-back remain physically unverified.
