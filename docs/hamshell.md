# hamShell — isolated candidate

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

## Deferred adoption

After physical acceptance, package the proven configuration in a
disableable NixOS module, establish login lifecycle and conflict-safe
declarative shortcut ownership, migrate the temporary Meta+Space binding
explicitly, and add post-publication palette reload. Build/validate in the
existing pinned non-flake environment. Do not merge this draft as an
accepted production component. No physical qualification or Nix build
has been performed for this new candidate yet.
