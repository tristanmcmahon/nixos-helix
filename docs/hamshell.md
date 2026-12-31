# hamShell

## Production: glass (owner visual acceptance, 31 December 2026)

Meta+Space toggles `helix-hamshell.service` (`desktop/hamshell.nix`): a dedicated Ghostty quick terminal that owns
`org.helix.hamShell`, starts with the graphical session and is D-Bus activatable.

- **Geometry:** DP-3, the top-left half (`--quick-terminal-size=28%,50%`, top), flush with the right-hand panel.
  Stock Ghostty centres a top-anchored quick terminal, so the module uses a small Ghostty patch that also anchors the
  left edge and ignores panels' reserved zones. It is the exact derivation `preview/hamshell-descent` built, so a switch
  reuses that store path: no Ghostty compilation.
- **Translucency:** `--background-opacity=0.85`, text fully opaque, in the Helix theme (Dawn Of Glory, Helix's
  aesthetic) via the published `theme/current/ghostty.ghostty`.
- **No blur:** Helix deliberately disables KWin's Blur effect (`desktop/theme.nix`), so KWin advertises
  `ext-background-effect-v1` with capabilities 0 and any blur request is a silent no-op. Enabling blur would change a
  global desktop setting (it also blurs Plasma panels); it is not part of this design.
- **Why the first glass experiment stayed opaque:** its launcher passed `--background-opacity=0.85
  --window-decoration=none` as one argument; Ghostty rejected the value. Every argument in the module is its own list
  item, and `tests/invariants/desktop.nix` asserts the exact quoted opacity argument (a mutation test merging the two
  flags makes the invariants fail).
- **Motion (not adopted):** vertical-descent and horizontal-entrance previews used a session-only KWin scripted effect
  matched by process ID. The owner chose glass without motion, so no effect is installed.

**Verify after a switch:** `systemctl --user cat helix-hamshell.service` shows the patched Ghostty and
`'--background-opacity=0.85'`; Meta+Space opens a translucent terminal in the top-left half.

**Rollback:** revert the "hamShell glass" commit and switch, or boot the previous generation. The previous production
shape was stock `pkgs.ghostty`, `28%,72%`, opaque. A switch restarts the unit, which ends the current hamShell session
(its shell and any running job): save work in hamShell first.

**Deferred experiments:** an illuminated lower accent edge, a brief accent-light sweep on first invocation, and a
refined prompt with contextual instrumentation.

## History: isolated candidate (December 2026)

The 13 December 2026 attended proof of concept established native Ghostty
1.4.0 layer-shell presentation on KDE Wayland, direct D-Bus activation of
org.helix.hamShell, Meta+Space through a manually configured KDE shortcut,
and matching shell PID and working directory after hide/show.

This candidate is deliberately separate from that running prototype. It
does not install or modify production configuration, global shortcuts,
Desktop Prime, the ordinary Ghostty profile, or the golden recovery entry.
The systemd transient user unit owns only the candidate Ghostty instance.
There is no new custom daemon, package dependency, or flake.

## Attended preview

From a normal terminal in the isolated checkout:

    bash scripts/hamshell-preview.sh start
    bash scripts/hamshell-preview.sh status
    bash scripts/hamshell-preview.sh toggle

Repeat toggle to dismiss. The existing Meta+Space shortcut continues to
target the old prototype. To test the candidate globally, temporarily
assign an unused shortcut in KDE (for example Meta+Alt+Space if free) to:

    busctl --user call org.helix.hamShellCandidate /org/helix/hamShellCandidate org.gtk.Actions Activate 'sava{sv}' toggle-quick-terminal 0 0

Remove only this temporary shortcut after testing. Do not overwrite
another registered shortcut.

Candidate geometry: 72% width, 28% height, 16pt text, 24/18 padding.
These are provisional, subject to operator acceptance. Native layer is
top, not overlay; keyboard interactivity is on-demand.

## Acceptance

- Hide/show preserves PID, working directory and foreground job.
- Summon from Firefox; dismiss and verify previous focus.
- Check geometry, response, task switcher and taskbar.
- Verify recall and Plane mode without moving the candidate or changing
  canonical geometry/minimized states unintentionally.
- Lock/unlock with candidate visible: lock must remain authoritative.
- Change palette with existing helix-theme, then invoke candidate reload.
  Verify visible and hidden candidate surfaces update without replacing
  the shell, while ordinary Ghostty's explicit profile remains selected.
  Test all seven palettes and restore the original one.
- Check ordinary Ghostty and the old prototype still behave as before.

    bash scripts/hamshell-preview.sh reload
    bash scripts/hamshell-preview.sh status

The reload is targeted at this unit's main process. It is deliberately
manual pending qualification: Appearance Authority currently publishes
its current pointer after the existing ordinary Ghostty reload. The
eventual integration needs a targeted reload after publication, not
another watcher or a process-name-wide signal.

Stop only after exiting/saving candidate work; stopping the unit ends
its PTY and running jobs.

    bash scripts/hamshell-preview.sh stop

## Login lifecycle (adopted 2026-12-31)

`desktop/hamshell.nix` installs hamShell as the `helix-hamshell` user service:
a dedicated Ghostty owning `org.helix.hamShell`, started with
`graphical-session.target`, restarted on failure, and D-Bus activatable, so the
Meta+Space toggle also revives it after a crash or a manual stop. Its shell
inherits the session PATH. The owner adopted it after the hand-started
instance died on the 2026-12-28 and 2026-12-31 reboots.

Still open: declarative ownership of the Meta+Space binding (today
`~/.local/share/applications/net.local.busctl.desktop`) and post-publication
palette reload (`systemctl --user reload helix-hamshell` does it by hand).
