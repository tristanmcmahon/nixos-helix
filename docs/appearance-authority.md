# Helix Appearance Authority

One canonical palette family, native inheritance first, explicit contracts
second, bounded adapters third. No new daemon or application patch.

## Published contract

The generator derives `palette.json` and `palette.css` from the existing
`config/theme/palettes.nix`, alongside each existing generated asset. Consumers
read `$XDG_CONFIG_HOME/helix/theme/current/palette.json` (default ~/.config).
Schema version 1 contains id, name, appearance (dark or light) and colors (all fourteen
canonical roles). CSS exports kebab-case --helix-* properties. Watch the
parent directory for atomic symlink replacement; reopen the file on change.
Consumers must tolerate absence and unsupported schema versions. Neither
contract requires Helix-specific code in an independent application.

## Ownership and recovery

`helix-theme NAME`, random and reapply serialize through a user-state flock.
The intended palette and an interruption marker are atomically recorded first.
Existing GTK and Zed owned-key merges remain in place; Steam CSS and Ghostty
Main are atomically replaced. Explicit Ghostty profile choices are preserved.
After the existing native application sequence, publish the current symlink
atomically and clear the interruption marker. This is not a transaction
across KDE, applications and files. A failed apply leaves the intended
selection and marker; reapply retries that palette, not a new random draw.
Never kill applications or alter recovery/lock/authentication policy. Existing
best-effort live application operations remain best effort.

`helix-theme status` is diagnostic and read-only. `helix-theme --check`
returns 0 for verified managed checks, 1 for drift/failure, 2 for incomplete
native checks (no KDE session, unavailable or unrecognised portal reply).
`helix-theme reapply` repairs managed state without rotating the palette.
Checks distinguish on-disk settings from actual application rendering.
Signal's dark mode, Steam renderer, Qt application rendering and future
adapters are not automatically certified.

## Native publication

KDE remains the colour scheme authority. Verify owned KDE colour keys with
kreadconfig6 and the real Settings portal via D-Bus. Upstream KDE portal
currently publishes QPalette::Highlight as accent-color, so expect the
selection role, not DecorationFocus. KDE derives color-scheme from window
background qGray < 192; KDE's GTK integration uses the same rule and writes
both GTK settings files when the colour scheme changes. Generate the contract
appearance (dark/light), per-palette GTK preference and GSettings preference
from that rule. Hot Dog Stand is light by this classification, despite its
dark canvas. The six regular palettes are dark. GTK retains Breeze Dark as
its widget theme, not arbitrary palette recolouring. Do not fight KDE's
asynchronous settings writer. The live 2026-12-12 qualification of #173
passed all managed checks for six palettes and found GTK 3/4 preference drift
for Hot Dog Stand. The corrected implementation (#177) passed the live
seven-palette retest. The portal is not assumed to force applications to
consume its accent. Native typography remains inherited, not newly managed.

## Qualification

1. Run quick and full release checks in an isolated worktree.
2. Deploy candidate with normal isolated deployment tooling; preserve golden.
3. Run helix-theme reapply, status and --check in a real Plasma session.
4. Apply Fern, Petrol and Hot Dog Stand; inspect KDE, GTK, Firefox, Signal
   (System), Ghostty Main and Zed. Confirm portal values and changes:
   busctl --user monitor org.freedesktop.portal.Desktop
   (stop with Ctrl-C). Restore a civilised palette afterward.
5. Select an explicit Ghostty profile and verify it survives reapply/rotation.
6. Verify lock/unlock, login, and Steam's separate skin/restart semantics.
7. Cold-login qualification: ensure the active palette and pointer agree.

Static fixtures exercise all seven contracts, atomic pointer replacement,
interruption marker, owned drift detection and override handling. Physical
rendering and portal notifications remain manual acceptance criteria.

## Qualification record — 2026-12-12

- #173 (837c73c): merged and deployed through the isolated deployer.
  Candidate and final runtime health, effective boot default, golden recovery
  readiness and consequential configuration checks passed. The previous
  generation was protected.
- Live reapply of Oxide: managed appearance checks passed, with the explicit
  Ghostty Ember override preserved. All six normal palettes passed the
  first transition sweep. Hot Dog Stand exposed GTK 3/4 preference drift;
  its KDE and portal checks passed.
- #177 (2e58e01): merged and deployed with the native preference correction.
  CI and Greeter Presentation passed; the attended full validation output
  showed successful closure build and Appearance Authority artifact checks.
- The second live sweep passed managed appearance checks for **7/7**:
  Fern, Petrol, Plum, Oxide, Amber, Rosewood and Hot Dog Stand. GTK 3/4,
  Zed, Steam CSS, KDE colour keys, published contract and pointer, XDG
  colour scheme and accent all passed. Ghostty remained on its deliberate
  Ember override. Hot Dog Stand's portal accent was (255, 0, 0), as expected.
  The sweep restored Oxide. Hot Dog Stand remains a useful high-contrast
  opt-in diagnostic palette, excluded from random login selection.
- Cold boot on 2026-12-12: login selected Rosewood, all managed checks
  passed, and the Ghostty Ember override survived. Desktop Prime's temporary
  qualification autostart also completed with 9 aligned, 0 failed.
- Remaining acceptance evidence: live deliberate drift/repair, portal change
  notifications, and individual application rendering
  (including Ghostty Main and Steam's separate skin application). Fixtures
  cover drift and repair logic; these are not claims of physical acceptance.
  No forced logout or reboot is needed solely to complete this record.

The implemented managed-state foundation is operational. No outstanding
implementation defect is indicated by the seven-palette retest.

## Deferred

Desktop Prime ordering requires coordination with its separate PR #171;
keep its changes separate and do not assume an arbitrary startup delay is a
guarantee. A later change should coordinate via a verified login readiness
signal, not poll continuously. Firefox has a separate [native theme adapter](firefox-appearance.md),
with signing and browser-rendering acceptance gated separately. The music player,
keyboard RGB and Google Chat CSS remain optional independent adapters. No per-app font rewrite or Signal
modification is part of this implementation.
