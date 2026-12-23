# Operation Planes: handoff checkpoint (2026-12-14, NZDT)

Written so a fresh Claude session can resume **without the originating conversation**. Read it fully before acting.
Nothing here is a claim of acceptance: the permanent panel is **not** physically accepted, the activity lamps do
**not** render yet, and nothing is deployed or merged.

## 0. Hard rules for whoever resumes

- **Do not touch `~/Projects/nixos-helix-prep`.** It is the owner's clean deploy worktree. Develop in a fresh clone
  (suggested: `git clone https://github.com/tristanmcmahon/nixos-helix.git ~/Projects/helix-planes-work`).
- **Do not merge #202 or #204, do not close #201 or #203, and do not run `accept-preview` or `retire`** until the owner
  has given visual acceptance. Merges need the owner's explicit word ("merge").
- **Do not restart or disturb the working desktop** unless the owner asks. The live panel is in preview (section 4).
  Never overwrite `~/.config/plasma-org.kde.plasma.desktop-appletsrc` or `plasmashellrc` while plasmashell runs.
- The estate tracker stays **read-only**: no new tracker polling, daemon or widget. The service-health feed remains the authority,
  hamStatus its presentation.
- No new daemon, no new telemetry subsystem, no exposed ports. Reuse the loopback Netdata child (`127.0.0.1:19999`).
- Keep application sessions intact (terminals, Firefox, Steam). Panel changes never kill apps; a plasmashell restart
  does not either (done once, section 4).
- Another agent (Codex, using the owner's git identity) was pushing to the `desktop/*` branches at the same time. **Always
  `git fetch` and fast-forward only; never force-push.**
- Private data: screenshots of the owner's screen contain private content (browser tabs, chat). Keep captures local,
  crop to the panel, delete after use, never commit. `~/.local/state/helix/panel-preview/` holds private config backups.

## 1. Objectives and acceptance (from the owner's commission)

**Engagement #201, first.** Replace the bottom general panel and the second launcher/hamStatus panel with **one
permanent, compact, horizontal panel in the unused strip above the top-right Desktop Prime terminal**, on DP-3,
**constrained to the right half**, filling only the measured strip. Graphite/Rosewood via the Appearance Authority
(inherit the Plasma theme; no new palette). One launcher/task mechanism; preserve unique pinned applications; keep the
system tray, clock and any other genuinely distinct function. Keep hamStatus's four health lamps, in order, **without
permanent labels** (group popups and tooltips preserved). Add **three adjacent local activity lamps, fixed order LLM,
CPU, GPU**, no permanent labels, hover identifies resource and activity, a small gap between the health and activity
banks, same lamp scale/theme, no animated graphs. Seven unlabeled lamps total.

Lamp semantics: **LLM must mean actual inference, not a loaded model, an available server, or generic GPU use**; if only
a process-activity proxy exists it must be declared as such. **CPU = utilisation deltas, not load average. GPU = actual
utilisation, not allocated VRAM.** Use Netdata first (existing loopback child, 5 s cadence, no extra sampler/daemon, no
privileged collector, no port exposure). Unknown is distinct from idle. Bounded sampling, quiet transitions.

Engineering/qualification: bounded reversible preview with backed-up state; keep the old panels until verified or have
tested restoration; capture before/after; test launchers, task switching, tray, clock, hamStatus feed/popups, every
retained function, normal and Plane modes, Desktop Prime recall, **login persistence**, recovery and rollback; no app
overlap or dead space; no abandoned preview artifacts afterwards. One PR with tests and docs; **close #201 only after
physical acceptance**. Acceptance: exactly one permanent panel at the top right; unique responsibilities preserved,
duplicates removed; approved window layout preserved; repeatable and reversible; **attended visual acceptance**; clean CI.

**Engagement #203, only after #201 is physically qualified.** Generalise Desktop Prime into **named Planes on one KDE
desktop** (no virtual desktops, no Activities, no duplicated app sessions, no new telemetry). Prime = the existing canonical
composition. **Gaze** uses the same measured lattice with a household-wide monitoring focus. **Games**: keep Prime's
right-hand windows and the permanent panel exactly; replace the left overlapping region with Steam, Heroic and hamCade
(reuse existing launchers and the ES-DE frontend); temporarily hide Firefox and restore its prior state. The permanent
panel and **hamShell are independent of Plane selection**. Switching = explicit named action or dedicated shortcut; only
minimise/reveal *uniquely identified* managed windows; preserve sessions and prior minimised/border state; never move
unrelated or fullscreen game windows; never change desktop/activity; recoverable. Sequence: qualify #201, generalise and
test against fixtures, preview Gaze locally, verify reversible switching and session continuity, qualify login/recovery,
merge one accepted change, reconcile via the estate tracker. No automatic activation.

**Owner's later shortcut instruction (relayed from the owner's ChatGPT session):** Meta+Numpad 1 = Prime, 2 = Gaze,
3 = Games, 0 = Plane mode, Meta+Space = hamShell. This replaces the older `Meta+Pause` / `Meta+ScrollLock`; the
"Move Plane shortcuts to Meta plus numeric keypad" commits implement it and are therefore **authorised**, not a defect.
Also: "Obtain my visual acceptance before permanent promotion." "Complete the engagement through the estate tracker's preserve,
integrate, verify and retire methodology. Refresh the estate assessment at closure. The tracker itself remains read-only."

## 2. Branches, commits, PRs, worktrees

| Item | State |
|---|---|
| Issues | #201 (panel), #203 (Planes): both open |
| PR #202 `desktop/panel-consolidation` (draft) | base `main`. Head after this checkpoint: `89aa355` (this document's commit). Before it `1055896` (my planner/rollback/plasmoid commit), before that `643b9c7` |
| PR #204 `desktop/named-planes` (draft) | stacked on #202, head `558ecff`; **not touched by me**; it contains `643b9c7` and the Plane controller |
| `main` | unchanged |
| Owner's deploy worktree | `~/Projects/nixos-helix-prep` (detached): **do not edit** |
| Dev clone | `~/Projects/nixos-helix-dev` (branch `vendor-partial`, owner's/earlier dev; not used for this work) |
| `~/Projects/helix-panel-preview` | a stale, clean, detached clone at `59a708b` (appeared today, not mine, no unique work). **Remove at closure** ("no abandoned preview artifacts") after confirming it is clean |
| My scratch clone | `/tmp/.../scratchpad/hx` (branch `work/panel`); disposable, everything is pushed |

Commits on #202 beyond the original author's work (all mine): `1055896` (planner for the real topology; mutation
sentinels and automatic rollback; plasmoid rewritten onto Netdata v2 context queries with tested logic) and the checkpoint
commit that adds this document, `scripts/panel-geometry.sh`, rendered-geometry verification, exact rollback and the plasmoid
`fullRepresentation`/`Component` changes.

The estate tracker (a separate private repository): its engagement pull request is open and unmerged, CI green.
The estate assessment refresh at the end of Planes is still owed (the tracker's reconcile command).

## 3. What exists in the code (candidate state, not deployed)

- `scripts/panel-consolidate.py`: `inventory`, `plan`, `auto-preview`, `accept-preview --accept`, `undo-preview`, manual
  `preview`/`retire`. Read-only: `inventory`, `plan`. Live mutation: `auto-preview`, `accept-preview`, `undo-preview`.
  - Plans the **real** topology: bottom panel + a **left-edge vertical** panel whose launchers are single-icon widgets
    (not a second task manager). Icons fold into the surviving task manager's pins in on-screen order; an icon is a
    duplicate only if already pinned, directly or via a `preferred://` pin resolved as KDE does (kdeglobals, else MIME
    default); unresolvable pins make it refuse. Duplicate kickoff/separator retire only if their General config is
    identical. hamStatus moves. The pager is left in place (owner decision pending).
  - Every mutating Plasma call must return its success sentinel (errors come back as plain text). A failed or
    mismatching preview is **rolled back automatically** and the active record is cleared only after the readback matches.
  - **Verification is rendered, not configured:** `scripts/panel-geometry.sh` asks KWin for every dock window; the tool
    requires exactly one top-edge panel window at the planned rectangle (`x=1919, y=0, 1921x49`, non-floating) and the
    side panel still present, polling until the layout settles. Plasma's own `length` property is **not** trustworthy.
  - Undo restores both panels (properties incl. min/max/floating/length) and the exact widget order via an `arrange()`
    that re-reads the real order after each single move (a plain `index` write does not converge).
- `scripts/test-panel-consolidate.py` (22 tests, offline): planner fixtures built from the real inventory, rendered
  geometry (including the full-screen-width failure), rollback, mutation sentinels.
- `plasmoids/org.alienrobot.helixactivity/`: three label-free lamps; logic in `contents/code/activity.js` (pure; imported by
  QML); `scripts/test-activity-lamps.cjs` (10 checks against real captured Netdata payloads; run `node` on it; CI step added).
  Queries: `systemd.service.cpu.utilization` instance `systemd_ollama.cpu` (LLM), `system.cpu` (CPU: all dims except
  iowait/guest), `nvidia_smi.gpu_utilization` (GPU), via `/api/v2/data?contexts=...&scope_instances=...&format=json2`. No
  catalogue pull (the old design re-downloaded a 4.9 MB catalogue every minute forever). Hysteresis, unknown = hollow ring,
  colours from `Kirigami.Theme` (accent = `focusColor`). LLM is a declared **process-activity proxy**.
- `docs/panel-consolidation.md` (updated for all of the above). CI: `scripts/test-panel-consolidate.py` runs from
  `scripts/checks/static.sh`; the node fixture has its own `ci.yml` step.

## 4. Live Helix state right now (do not disturb)

Single output DP-3 3840x2160, KDE Plasma 6.8 Wayland. The session predates this work (up since 2026-12-12 evening).

- **The preview is LIVE.** `~/.local/state/helix/panel-preview/active.json` exists (private; contains the original
  inventory and rendered-geometry baseline).
  - Panel `2`: **top edge, right aligned, height 49, non-floating, min=max length 1921, hiding none**. KWin reports it at
    `x=1919 y=0 1921x49`. Widgets in order: kickoff(3), pager(4), icontasks(5; **8 pins** = the original 6 + hamCade + Obsidian),
    separator(6), hamStatus(77), clock(19), show-desktop(20), system tray(7).
  - Panel `48`: the original **left-edge vertical** panel is still present (kickoff 49, separator 52, icons 78/71/72/73/74/75)
    with `hiding=dodgewindows`. It is to be retired only on acceptance (drop list: 49,52,71,72,73,74,75,78).
  - **No activity applet is currently in the panel** (the test instance was removed; see section 5 for why).
  - The installed package `~/.local/share/plasma/plasmoids/org.alienrobot.helixactivity` equals the repo working tree
    (the real QML, not any debug copy).
- plasmashell was **restarted once** (`plasmashell --replace`) to test login-like persistence of the layout; no
  application window or process was affected. The layout (position, size, order) persisted.
- Known cosmetic state: after the move, hamStatus's lamps sat very close to the clock until the shell restart (it kept a
  vertical-panel width); after the restart the spacing was normal. Re-check once the lamps exist.
- `~/.config/helix/panel.json` (the accepted reservation) does **not** exist; it is written only by `accept-preview`.
- The recall controller is not loaded from this branch; the live Prime layout was not changed by me. The terminal sits at
  `y=49, height=807` (bottom edge 856), i.e. there is a 49 px strip above it. Its **cause is not established** (a
  cell-snapping client would leave slack at the bottom, not the top; this controller requests `y=0` without a reservation).
- Appearance: Oxide palette (accent `#BE7A55`, background `#0B0D0C`), published at `~/.config/helix/theme/current/palette.json`.

## 5. Physical qualification: results so far

1. **First preview: FAILED visual acceptance.** The panel spanned the entire screen width (launchers covered Firefox's tab
   bar). Cause: for a custom-length panel Plasma uses `minimumLength`/`maximumLength` (both were 3840); `length` was ignored,
   and my readback checked `length`, so it falsely passed. Rolled back with the tool's undo.
2. **Undo exactness defects found and fixed** (length of the side panel, widget order not converging).
3. **Second preview: containment PASSES** (compositor rectangle `1919,0,1921x49` and pixel inspection: Firefox's tab bar
   fully clear, panel only in the right half, launchers at its left end, hamStatus, clock, tray on its right). Survived a
   plasmashell restart.
4. **OPEN DEFECT: the activity lamps do not render.** The widget instantiates and is allotted ~35 px of panel width (the
   tray shifted left when it was appended) but draws nothing. Findings, in order:
   - Even a trivial `Rectangle { color: "red" }` compact representation (no imports beyond QtQuick/plasmoid) draws nothing,
     whether positioned after hamStatus or appended at the end. So this is **not** my lamp QML, theme colours, the JS
     import, or the `update` name clash (all ruled out by experiment).
   - A stock `org.kde.plasma.digitalclock` added by the same scripting path renders; a **second `org.alienrobot.hamstatus`**
     (also a local kpackage) renders. So scripted adds and local packages work.
   - No QML error text anywhere in the journal (`journalctl --user -b`), including plasmashell's own PID. `plasmawindowed
     org.alienrobot.helixactivity` opens a blank window and prints nothing (no full representation then).
   - Package-level differences from hamStatus: hamStatus has `contents/config/main.xml` and `contents/config/config.qml`
     (+ configGeneral.qml) and an `install.sh`; the activity package has none of these. Directory/file permissions and
     ownership are identical; both are installed with `kpackagetool6`.
   - **Hypotheses to test next, cheapest first** (change the *installed* copy, then replace the widget with
     `panelById(2).addWidget(...)` appended at the end, then crop the panel strip from a screenshot):
     (a) add `contents/config/main.xml` (an empty `<kcfg>` with a General group) and `contents/config/config.qml`;
     (b) metadata parity with hamStatus (`Authors`, `Website`); (c) clear plasmashell's QML cache
     (`~/.cache/plasmashell/qmlcache`) and `kbuildsycoca6`, then replace the widget; (d) add `Plasmoid.constraintHints`/
     `Layout.minimumWidth` on the root; (e) read how hamStatus declares `Plasmoid.*` at its root and mirror it.
     Use hamStatus as the known-good control and bisect against it.
5. Not yet done: any measurement of the panel's own overhead after the lamps exist (baseline recorded, section 7), the
   owner's visual acceptance, login (real logout/login) persistence, rollback exercised after acceptance, launcher/tray/clock/
   hamStatus popup functional checks on the new panel, Prime recall against the accepted reservation.

### UPDATE (later the same session): the lamp-rendering defect is diagnosed and fixed in the repo, not yet visually accepted
Root causes, found by bisecting against hamStatus with throwaway probe packages: (1) the package needs a real
`contents/config/main.xml` (with at least one entry) plus `config.qml` and `configGeneral.qml`; (2) a `preferredRepresentation`
line was unwanted; (3) **Plasma sizes a panel applet from `Layout.*` hints on the root `PlasmoidItem`, not from the compact
item**: without them it allots a ~32 px square cell, so three lamps (66 px) and hamStatus's four pips (about 116 px) overflowed
into their neighbours. hamStatus had never been sized for a horizontal panel. Fixes committed: root Layout hints in both
`helixactivity` and `hamstatus` (compact size defined once), config files added. Probes showed both applets allotted the full
width with a gap between the banks. Also: re-adding a widget under the SAME plugin id after edits can reuse a stale cached
instance; restart plasmashell (`plasmashell --replace`) or test under a fresh probe id.
Live state at the end: both fixed packages are installed (== repo), plasmashell was restarted a third time, panel 2 order is
kickoff, pager, tasks, separator, hamStatus(77), helixactivity(79), clock, show-desktop, tray; compositor dock `1919,0,1921x49`.
**Verified afterwards (2026-12-14 ~10:04 NZDT):** a panel-only crop shows all seven unlabelled lamps: four green hamStatus pips,
a clear gap, three idle (dim-dot) activity lamps, then the clock with no overlap. Overhead: the restarted plasmashell (pid
changes on restart; find it with `pgrep -a plasmashell`, not by name match) used 0 CPU-seconds over a 60 s window, RSS 393 MB
(baseline 348 MB, but that was a 39 h-old process; the comparison is confounded), 17 threads. One lamp query: about 10 ms,
11 KB; 36 queries per minute in total.
**Not yet done:** watching the LLM/CPU/GPU lamps change state during real activity (all three were idle at the check), threshold
tuning with the owner, and the owner's visual acceptance.


### UPDATE 2 (appearance pass, 2026-12-14 afternoon): geometry APPROVED by the owner; aesthetics in progress
- **Owner approved the panel geometry.** Lamp aesthetics and panel theming were then requested: jewel-like lamps (smaller, dimmer,
  cooler, smoked glass and muted celadon; no rings, outlines or conspicuous glow) and a panel that reads as Helix, not stock KDE.
- **Lamps done and live:** both banks (hamStatus pips and activity lamps) are softly shaded beads drawn *directly in each delegate*.
  A custom component type, inline (`component X:`) or as a sibling `.qml` file, makes these applets fall back to their package icon
  (found by bisection); do not reintroduce one. Palette: idle/unknown smoked glass, healthy/active muted celadon, degraded muted amber,
  down muted rosewood. hamStatus's on-demand popup keeps its own styling.
- **Panel surface: root cause found.** The Plasma Style was `breeze-dark`, which ships a fixed `colors` file (Window bg 32,35,38,
  blue-grey) that overrides the active Helix scheme (Oxide Window bg 29,25,23) on every Plasma surface; the plain `default` style
  has no such file and follows the scheme. New repo-owned style `config/plasma/desktoptheme/helix/` (no `colors` file; overrides only
  `widgets/tasks.svg`, scaling the idle/minimised/hover/focus opacities by 0.30/0.40/0.50/0.55 so task chrome is quiet). Packaged and
  applied in `desktop/theme.nix` (`plasma-apply-desktoptheme helix || ... breeze-dark`), checked in `scripts/checks/desktop.sh`
  (must exist, must not ship `colors`), documented in `docs/theme.md`.
- **Live state:** the style was applied to the running session only (`plasma-apply-desktoptheme helix`, theme copied to
  `~/.local/share/plasma/desktoptheme/helix`). **Helix's login script still applies `breeze-dark` until this branch is deployed**, so the
  next login reverts the look; deployment is the owner's rebuild. Revert immediately with `plasma-apply-desktoptheme breeze-dark`.
- Not yet done: the owner's look at the themed panel; `panelOpacity` is still adaptive (check it never turns translucent); the
  tray/clock chrome is untouched (bright for legibility).

### UPDATE 3 (restraint pass): quiet default state, live
Tiles removed (thin markers only), tray consolidated behind the chevron (config in `docs/panel-consolidation.md`, "Quiet default
state"; **`undo-preview` does not restore the tray's `hiddenItems`**), icon box stays 32 px (Plasma steps; `PanelIcons` tested and
reverted), show-desktop and pager left in place. The chevron drawer was **not click-tested by me** (no input injection): the owner
should click it, click outside, and confirm a notification still surfaces inline. Open: whether to retire show-desktop/pager.


### UPDATE 4: custom task widget prototype, indicators on the top edge, and the real Ghostty/Plane finding
**Indicators (done, live):** the Helix Plasma Style now draws no tile or bottom highlight in any state; state is a 2 px line on the
panel's TOP edge (muted focus-colour/rosewood = focused, much dimmer neutral = running/minimised, brighter neutral = hover, none =
launcher not running; urgent keeps its colour). `scripts/generate-helix-plasma-style.py` regenerates it and verifies every non-top
frame part is fully transparent. This styles the STOCK task manager.

**Icon desaturation: feasible, prototype live alongside the stock widget (NOT replacing it).** Stock icons are drawn in compiled
Plasma code and cannot be recoloured; but `QtQuick.Effects.MultiEffect` works inside plasmashell (verified with a probe). New package
`plasmoids/org.alienrobot.helixtasks` is built on Plasma's own `org.kde.taskmanager` `TasksModel` (same engine as the stock task
manager), draws 28 px icons in a 42 px cell, desaturates locally (saturation -0.88, contrast +0.10; dims by opacity so dark icons keep
their shape; hover brightens), and draws the same top-edge state lines itself. Implemented: pins (config `launchers`, default = the
live pins), application grouping (click on a group activates its first window), launch (click a launcher / middle-click), activate
and toggle-minimise, urgent colour, tooltip, context menu (New window, Pin/Unpin, Close). **Missing versus the stock widget:**
drag-to-reorder, a group window popup, the full context menu (move to desktop, keep above, etc.), thumbnails, audio/progress badges,
jump lists, `Meta+number` task shortcuts, a settings UI. It currently sits at the END of panel 2 (after the tray chevron) so the two can
be compared; promotion = remove `icontasks`, move `helixtasks` into its slot, carry the pins over. `undo-preview` removes it.
**Hard rule learned:** applets must not define custom component types (inline `component X:` or a sibling `.qml`): they then fail
to load and Plasma shows the package icon. Everything is drawn directly in the delegate. Also: re-adding a widget under an id that
already failed once can reuse a cached failed instance; iterate with fresh probe ids or restart plasmashell.

**Ghostty in Plane mode: root cause found and the FIX IS NOW COMMITTED on #204's branch (`desktop/named-planes` `1fa8643`, with `scripts/test-ghostty-identity.cjs`, 9 checks, in CI; the existing 28 Plane checks are unchanged). It is NOT live-qualified, and #202's `recall.js` does not have it (the two branches must be reconciled when #204 is rebased onto #202).** The controller already sets
`noBorder = true` on every managed window in Plane mode and restores each window's prior state on exit (`savedBorders`/
`restoreBorders()`); that is why Firefox, Heroic, Steam and the music player are borderless while Ghostty keeps its title bar. The log says
`skip ghostty: 2 matches`: there are two Ghostty windows (the visible one and a minimised one at ~1195,679 1674x887), and `matches()`
only accepts a single window within 0.51 px of the canonical rectangle. Ghostty snaps to character cells (live: x=1920 y=49 1920x807
against a 1921x856 target), so it can NEVER match, and is skipped as ambiguous. Fix (as implemented): identify the canonical terminal by containment, not
equality: not minimised, on the canonical output and desktop, frame inside the target expanded by 1 px, and at least ~80 % of the target
area; accept it only if exactly one window qualifies; and give `verify` the same tolerance for Ghostty (its right and bottom edges
within one cell). Fixtures cover: a snapped terminal beside a minimised second Ghostty, two qualifying windows (refused), an off-slot window (not
canonical), Plane mode stripping and restoring decorations. Remaining: qualify live: toggle Plane mode with the owner present (recall REPOSITIONS windows),
confirm Ghostty loses its title bar and icon, its content begins directly under the panel, and that leaving Plane mode restores the
decorations without restarting Ghostty. The Firefox/panel/Ghostty seam (one clean vertical boundary, no shadows or bevels) was NOT
worked on: candidates are the canonical 1 px overlap (left slots 0..1919, right slots 1919..3840), KWin shadows (`breezerc`
ShadowStrength 180, OutlineIntensity 35) and the panel at x=1919.

**Still open from the latest commission:** promote or discard the task widget after the owner's look; the Ghostty fix and seam work
above; making all accepted appearance changes declarative (the style and tray list are partly repo-owned, the tray `hiddenItems` and
live theme are session state); the owner's visual acceptance of everything.


### UPDATE 5 (2026-12-14, late): PANEL ACCEPTED; Plane mode qualified live; seam cleaned
- **The owner accepted the panel** ("accept the panel") and **`accept-preview` was run**: panel `2` is now the ONLY panel (KWin: one dock
  at `1919,0,1921x49`), the old left panel is retired, 8 pins kept, `~/.config/helix/panel.json` = `{"output":"DP-3","width":1921,
  "topInset":49}`, `active.json` cleared. **`undo-preview` no longer applies.** Rollback is now OFFLINE: stop plasmashell (leave the
  session), copy `plasma-org.kde.plasma.desktop-appletsrc` and `plasmashellrc` from `~/.local/state/helix/panel-preview/
  1797194393887899795` (pristine original) or `...1797204615730791573` (just before retirement) back over `~/.config/`, delete
  `~/.config/helix/panel.json`, log in. The tray's `hiddenItems`, the Helix theme and the prototype widget are separate (see UPDATE 3/4).
- **The Planes controller had never loaded on the owner's KWin**: object spread (`{...rect}`, recall.js line 492) is a syntax error in
  KWin's script engine (journal: `error: Unexpected token '...'`), which Node fixtures cannot see. Fixed on `desktop/named-planes`
  (`d8f4413`) with a CI guard (`scripts/test-ghostty-identity.cjs`, 13 checks) that refuses object spread/rest, optional chaining and
  nullish coalescing. Always read `journalctl --user -b | grep error:` after loading a KWin script.
- **Live controller:** loaded from a clone of `desktop/named-planes` with `scripts/workspace-recall.sh --preview` (it refuses to replace
  a loaded one: run `--unload` first, only with Plane mode OFF). Shortcuts now `Meta+Num+1` recall, `Meta+Num+0` Plane mode. Gaze/Games
  are not configured (no `gaze.json`/`games.json`). It is session state, not declarative: it will not survive a login.
- **Plane mode qualified live (owner pressed Meta+Num+0):** log `plane on` and `verified 5 aligned, 0 failed`, no `skip ghostty`;
  Ghostty's title bar and icon are gone and its content starts directly under the panel. **Confirmed by the owner (2026-12-14):** pressing
  Meta+Num+0 again restores Ghostty's decorations without restarting it, so the live Plane-mode round trip for the Ghostty fix is qualified.
- **Seam:** the Helix Plasma Style now also replaces `widgets/panel-background.svg` (generator): square corners, solid fill (default is
  85 % opaque), shadow parts off, every hint untouched. Verified at 4x: clean straight vertical boundary at the half, square panel
  corner, no shadow on the terminal. Remaining and not Helix's to change: Firefox draws its own window buttons (+ and the chevrons and
  close) in its tab strip; hiding them is a Firefox profile change (userChrome.css), not done. Firefox's tab strip bottom edge (y~44)
  and the panel's (y=49) differ by ~5 px: fixed by Firefox's own density, or by changing the approved panel height (not done).
- **Still open:** promote or discard the Helix Tasks widget;
  make the controller and theme declarative (login autostart already exists in the repo for the controller; deployment is the owner's
  rebuild); Gaze and Games; reconcile `desktop/named-planes` onto `desktop/panel-consolidation`; refresh the estate assessment at
  closure (the tracker's engagement pull requests are merged).


### UPDATE 6: launcher helix icon: ABANDONED for now (owner: "never mind, I'll fix it later"); stock Kickoff icon restored
Nothing from this attempt is committed or live. What was learned, for whoever returns to it:
- **How:** Kickoff's compiled QML cannot be read or wrapped, and its menu is anchored to the Kickoff widget itself (the shell's
  `activateLauncherMenu` needs a Kickoff applet in a panel), so a custom launcher widget cannot reuse the native menu. The only
  in-place lever is Kickoff's own config: set `General/icon` to an SVG path (NOT `useCustomButtonImage`/`customButtonImage`, which
  Plasma 6.8 ignores). Revert with `icon=start-here-kde-symbolic`.
- **Palette-correct source:** add `config/theme/templates/launcher.svg` with `@accent@`/`@text@`/`@surface@` placeholders;
  `scripts/generate-theme-family.py` renders every file in `templates/` for each palette automatically, and `~/.config/helix/theme/
  current/launcher.svg` would then follow the palette. The lockscreen emblem copied literally (thin strokes, one crossing) reads as a
  twisted ribbon at 26 px. What read better: one full turn (two real crossings), 3 px strands (one `@text@`, one `@accent@`), a real
  over/under crossing (a `@surface@` halo stroke under whichever strand is in front), no rungs.
- **Stale cache trap:** Plasma caches the rendered icon by PATH; rewriting the same file shows the OLD render (the owner saw a stale thin
  version with rungs). Use a new file name per revision, or restart plasmashell. A palette change within a session has the same issue.
- **Hover:** a hovered Kickoff icon is rendered noticeably brighter (verified with an injected pointer), so a gentle brighten is native;
  a soft glow/halo is not achievable from a static SVG. A real glow would need a custom widget, which loses the native menu (above), or a
  Plasma Style hover element if Kickoff's button uses one (unverified).
- **Hover testing:** `/dev/uinput` is writable by this user (ACL). A short-lived virtual absolute pointer works if it measures where
  it landed (KWin maps it imprecisely) and restores the original pointer position afterwards; `kdotool getmouselocation` reads the pointer.

## 6. Background findings (do not repeat these investigations)

- **Live topology** (read-only inventory): bottom panel 2 (kickoff, pager, task manager with 6 pins, separator, tray, clock,
  show-desktop; floating, 44 thick renders as a 60 px window) and side panel 48 (location *left*, vertical, 285 long custom,
  kickoff, separator, six single-launcher icons: Firefox, Ghostty, Steam, Obsidian, hamCade, **hamCade again**, plus hamStatus).
  Firefox/Ghostty/Steam are already reachable from the survivor's pins (Firefox via `preferred://browser`: MIME default is
  `firefox.desktop`, file manager `org.kde.dolphin.desktop`); **hamCade and Obsidian are the only unique launchers**.
- **Telemetry** (Netdata child v2.12.3, 3466 charts, 5 s cadence): no inference-specific chart exists. Ollama's `/api/ps`
  is residency only, `/metrics` is 404, the journal logs only completed requests, the hamLLM usage log is opt-in and
  completion-only. Chosen LLM signal: `ollama.service` cgroup CPU as percent of one core (a declared proxy; misses
  requests shorter than a sample and could miss GPU-bound decoding at low CPU). **Observed during real inference:** GPU 95 %,
  ollama.service about 449 % of one core; idle about 0 %. Desktop-only GPU use idles at 2-7 %, hence the GPU on-threshold
  of 15 % with hysteresis. `system.cpu` has no usable `idle` dimension; busy = non-iowait dimensions. Query costs 1-23 ms,
  1.6-11 KB. Initial thresholds (tunable, to be tuned at acceptance): on above 25 / 25 / 15, off below 10 / 15 / 8 for
  LLM / CPU / GPU, two samples to light, three to extinguish, freshness 15 s.
- **Code review of #202/#204** (a read-only fork, all findings actioned unless listed here): Gaze/Games verification
  tolerance is 0.51 px, which will revert on any cell-snapped window (#203, **open**); `restoreGaze` re-minimises every
  Gaze window instead of restoring prior minimised state on normal exit (#203, **open**); Games needs Steam, Heroic and
  Firefox already running and the ES-DE binding is local-only (`~/.config/helix/games.json`, no example in repo);
  Gaze's "household-wide monitoring focus" is not represented (slots come from a local `gaze.json`); the hamStatus-colour
  hard-coding is pre-existing; `evaluateScript` errors come back as text (fixed); `write_reservation` runs after the old panel
  is removed (low, open); `workspace-recall.sh` validates `panel.json` only after clearing shortcuts (low, open);
  `scripts/checks/static.sh` cannot run standalone (use `scripts/check.sh --quick`).
- Rejected: (1) relying on Plasma's `length` readback; (2) full-catalogue chart discovery (4.9 MB per minute); (3) counting
  iowait as busy CPU; (4) treating model residency or generic GPU use as inference; (5) a monitoring daemon; (6) merging the
  two task managers (the side panel has none); (7) inferring the strip's cause from Ghostty cell snapping (withdrawn);
  (8) a floating panel (renders with margins and would overlap the terminal); (9) moving the icon widgets across (they are
  folded into pins instead).

## 7. Backups, rollback, baselines

- **State directory (private):** `~/.local/state/helix/panel-preview/`. Timestamped copies of
  `plasma-org.kde.plasma.desktop-appletsrc` and `plasmashellrc`, taken before every mutation:
  `1797194393887899795` = **the pristine original, before any preview**; `1797194623397401663` = immediately before the
  current preview. (The others are pre-undo copies.) These are not transactional snapshots.
- **Normal rollback (preferred):** from a checkout of this branch, `python3 scripts/panel-consolidate.py undo-preview`. It
  restores both panels, the 6 pins, and the exact widget order, then verifies config and the compositor's view; it keeps
  `active.json` if it cannot verify. Check afterwards with `inventory` and `bash scripts/panel-geometry.sh`.
- **Offline rollback:** only with plasmashell stopped (leave the session), copy the two files from `...393887899795/` back
  over `~/.config/`, log in again. Never overwrite them while plasmashell runs.
- **Baselines (pre-work):** plasmashell RSS 348 MB, 118 CPU-s over 39 h (about 0.08 %), no measurable CPU in a 30 s window,
  48 threads. After the lamps render, compare over a few minutes (`ps -o rss,cputimes,nlwp -p $(pgrep -f bin/plasmashell|head -1)`).
- Package: remove with `kpackagetool6 --type Plasma/Applet --remove org.alienrobot.helixactivity`; reinstall from the repo with
  `--upgrade plasmoids/org.alienrobot.helixactivity`. The package install is imperative (like hamStatus); declarative
  installation remains to do.

## 8. Decisions already made

- Panel design: survivor = the bottom panel (moved to top, right-aligned, 1921 x 49 at x=1919, non-floating, hiding none);
  the canonical right-hand slot is `x=1919, width=1921` (the controller's lattice and `panel.json` validation require
  width 1921). Panel order: kickoff, pager, tasks, separator, **hamStatus then activity lamps**, then clock, show-desktop,
  tray (the final tray position is cosmetic; revisit at acceptance).
- hamCade and Obsidian are added to the task manager's pins (`applications:hamcade.desktop`, `applications:obsidian.desktop`).
- The activity lamps use Netdata v2 context queries; no discovery; LLM proxy declared; unknown shown as a hollow ring.
- Shortcuts follow the owner's ChatGPT instruction (section 1).
- **Pending owner decisions:** retire the pager (a single virtual desktop makes it moot; deliberately left in place);
  final tray/clock order; lamp thresholds after a real-use trial; whether hamStatus should be recreated rather than moved
  if its width misbehaves on an accepted layout.

## 9. Next steps, in dependency order

1. Fresh clone, `git checkout desktop/panel-consolidation`, run `python3 scripts/test-panel-consolidate.py` and
   `node scripts/test-activity-lamps.cjs` (expect 22 and 10). Verify the live state with `inventory` and
   `bash scripts/panel-geometry.sh` (expect the dock at `1919,0,1921x49` and the side dock). **Do not re-run `auto-preview`**:
   the preview is already live and `active.json` exists.
2. (Lamp rendering fixed in the repo; see the UPDATE in section 5.) Visually verify the seven lamps and their spacing. Test with a throwaway widget *appended* to panel 2,
   screenshot-crop the panel strip (`spectacle -b -n -f -o file`, then crop with `nix shell nixpkgs#imagemagick -c magick`),
   delete the capture afterwards. Remove any test widget when done. Then re-add the real applet immediately after hamStatus
   (`widget.index = hamStatus.index + 1`, then verify the order in `inventory`).
3. Confirm the lamps' behaviour live: unknown/idle/active (the research campaign provides real inference; hover tooltips);
   tune thresholds with the owner; measure overhead against the baselines.
4. Re-verify the compositor rectangle and take a panel-only crop for the owner. **Ask the owner for visual acceptance.**
5. Only after acceptance: `python3 scripts/panel-consolidate.py accept-preview --accept` (verifies retained identities and pins,
   retires panel 48, writes `~/.config/helix/panel.json`); inventory again; exactly one panel. Then reload the recall
   controller with `scripts/workspace-recall.sh --preview` from this branch (leave Plane mode first), and verify Prime recall
   against the accepted reservation (terminal at `y=49, height=807`).
6. Qualify: launchers and task switching, tray controls, clock, hamStatus popups, no overlap or dead space, full-screen game
   behaviour, **real logout/login persistence**, rollback drill. Then update `docs/panel-consolidation.md`, push, let CI pass,
   mark #202 ready, and **wait for the owner's "merge"**. Close #201 only after physical acceptance. Delete
   `~/Projects/helix-panel-preview` (clean) and any leftover scratch.
7. **#203:** rebase #204 onto the accepted #202; fix the review findings (verification tolerance for cell-snapped windows;
   restore prior minimised state on normal Gaze exit; document or exemplify `gaze.json`/`games.json` without private data;
   represent the household-monitoring focus only from existing sources, no new telemetry); run `node scripts/test-named-planes.cjs`;
   preview Gaze locally and verify reversible switching and session continuity; qualify login/recovery; one accepted change.
8. Closure: refresh the estate assessment (the tracker's reconcile command), record the outcome in an engagement document there,
   and confirm the engagement pull request's status. The tracker stays read-only.
