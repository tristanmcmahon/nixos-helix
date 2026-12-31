# Permanent Helix panel — engagement #201

One top-right permanent panel, shared by Prime and future Gaze. No virtual
desktop dependence. The existing hamStatus compact representation already has
no labels: preserve it and its popup. The local activity bank belongs beside it,
in LLM / CPU / GPU order, lamp-only with hover identification.

## Attended migration candidate

Run `python3 scripts/panel-consolidate.py inventory` in the live Plasma session.
It is read-only and reports panel identities, positions, widget IDs, ordering
and launcher configuration. Keep the output local if it contains private
launchers. Also run `bash scripts/workspace-capture.sh` and measure the real
top-right gap; the current canonical Ghostty target starts at y=0.

The tool uses Plasma's documented existing-widget move API, rather than
recreating applets. Review actual launcher contents and consolidate pins before
classifying any applet as redundant. Do not classify two applets as duplicates
merely because their plugin types match. Choose the bottom panel as the
surviving containment. Run the preview with explicit IDs, measured height,
width (default 1921), moved widget IDs and duplicate IDs:

    python3 scripts/panel-consolidate.py preview --bottom B --right R --height H --move IDs --duplicate IDs

The preview moves the bottom panel and selected existing widgets. The right
panel and unselected widgets remain. It is a live mutation, not an isolated
render. Before running, ensure Plasma's settings have been saved and keep a
known-good full configuration backup. The tool also copies the two on-disk
configuration files into a private timestamped state directory before every
mutation; these are not a transactional live snapshot. To restore, leave the
Plasma session, back up the current state separately, restore both files from
the original preview backup while plasmashell is stopped, then log in again.
Never overwrite the files while plasmashell is running. Do not retire before
verifying that rollback is available.

Inspect live geometry and all applet settings, merge launcher pins and order
widgets as needed. No automatic deletion is made in the preview. Only after
attended acceptance, inventory again and explicitly list the remaining
duplicate IDs:

    python3 scripts/panel-consolidate.py retire --target B --source R --duplicate IDs --accept

Re-run inventory and verify exactly one panel, unchanged applet IDs/settings
for retained functions, recall geometry, full-screen games and login.
A second preview or retirement fails closed when the original topology is
absent. No login hook; Plasma persists the accepted configuration.

## Automated attended preview

Install the activity package, then run:

    python3 scripts/panel-consolidate.py plan
    python3 scripts/panel-consolidate.py auto-preview

The planner uses the live containment inventory and read-only Desktop Prime capture.
It measures the terminal's actual top gap and fails if the geometry is not qualified.
It merges the two known task-manager launcher lists (bottom manager retained)
and moves unique right-panel applets. Ambiguous duplicate plugins cause refusal,
not deletion. The preview leaves the old right panel and its redundant task
manager intact until explicitly accepted. The activity applet is placed immediately after hamStatus.

After physical inspection, use `python3 scripts/panel-consolidate.py accept-preview --accept`
to verify retained identities, pins, geometry and retire the remaining panel, or
`python3 scripts/panel-consolidate.py undo-preview` to restore the original
layout and settings while both containments still exist. The plan and backups
remain local. Acceptance writes ~/.config/helix/panel.json, the single measured
right-half reservation consumed by the KWin recall loader on reload/login.
Leave Plane mode before unloading the old controller and preview this checkout's
workspace-recall.sh. Verify Prime recall and Plane mode against the accepted panel.
Post-retirement restoration uses the offline backup as above and removes the
accepted panel.json reservation before reloading the previous controller.

## Live inventory (2026-12-14) and what the planner does with it

Inventoried read-only from the running session (one DP-3 output, 3840x2160):

- Bottom panel `2` (the survivor): kickoff, ~~pager~~ (retired), task manager (pins: System Settings, `preferred://filemanager`,
  `preferred://browser`, Ghostty, Steam, Heroic), separator, system tray, clock, ~~show-desktop~~ (retired).
- Side panel `48`: a **left-edge vertical** panel (not the right edge): a second kickoff, a second separator, six
  single-launcher icon widgets (Firefox, Ghostty, Steam, Obsidian, hamCade and **hamCade again**) and hamStatus.

The side panel has no task manager, so there is nothing to merge task-manager-to-task-manager. The planner instead:

- reads each icon widget's launcher target and folds it into the surviving task manager's pins, in on-screen order;
  an icon is a duplicate only if its desktop file is already pinned, directly or through a `preferred://` pin resolved
  as KDE does (kdeglobals, otherwise the MIME default: here Firefox and Dolphin). An unresolvable `preferred://` pin
  makes it refuse rather than guess. Result here: **Firefox, Ghostty and Steam are already reachable; hamCade and
  Obsidian are the unique launchers added; the second hamCade contributes nothing.**
- retires a second kickoff or separator only when its whole General configuration equals the survivor's;
  any other duplicate plugin needs explicit review;
- moves hamStatus; adds the activity applet after it. The pager is left in place: with one virtual desktop it does
  nothing useful, so it is **retired** (owner decision, 15 Dec 2026; see "Retired widgets").

Both panels auto-hide today (`dodgewindows`); the permanent panel is `hiding=none`.

### The top strip
A strip of 49 px exists above the Prime terminal on the right half (the live terminal is at `y=49, height=807`; its
bottom edge is at the canonical 856). Its cause is **not established**: this controller requests `y=0` unless a
reservation exists (`~/.config/helix/panel.json`, absent), and a client that snaps to character cells would leave its
slack at the bottom, not the top. The planner therefore measures the strip but accepts that measurement only as the
panel thickness; acceptance writes the reservation, after which the controller places the terminal deterministically
below the panel instead of relying on how it got there. The terminal is 1920 wide at `x=1920` (right edge 3840), so the
gap check accepts a 1920 or 1921 wide slot anchored to the right edge.

## Justification (commission #9)
Left: K-menu (tasks, separator as before). Right: the seven jewels (hamStatus pips, then the three
activity lamps), the clock, then the utility drawer (system tray chevron). There is no spacer applet:
the task manager is the flexible element. `RIGHT_GROUP` in `scripts/panel-consolidate.py` is the single rank list;
the preview script arranges the panel from it, `panel_order()` mirrors it for tests, and `validate_preview` rejects
a readback in any other order (so `auto-preview` rolls back automatically). Widget IDs, pins, theme, lamp telemetry
and the drawer's `hiddenItems` are untouched; only the order changes.

`org.alienrobot.helixtasks` declares `Layout.fillWidth` with a one-cell minimum: it grows into the gap and, under
overflow, shrinks and clips instead of displacing the group to its right. Promotion of helixtasks into the stock
task manager's slot must keep the group's order (the stock manager already fills the panel).

Offline CI: `python3 scripts/test-panel-consolidate.py` (class `JustificationTests`: rank order, idempotence,
script/Python rank agreement, readback rejection, QML elasticity). These cannot prove the rendering.

### Physical acceptance (attended, not yet done)
1. `auto-preview`, then `bash scripts/panel-geometry.sh`: dock still `1919,0,1921x49`, one side dock.
2. Visually: K-menu flush left; tasks start immediately after it/pager/separator; jewels, clock and drawer flush
   right with no gap between them; the free space is empty and every task icon stays left-packed.
3. Pin enough launchers (or open windows) to exceed the free space: tasks shrink and clip; jewels, clock and drawer
   do not move, and the drawer chevron still opens and dismisses.
4. Lamps and hamStatus still update and hover; clock opens; pins identical to `inventory` before/after.
5. Retired widgets: the pager and show-desktop button are gone from the panel; **press Meta+D**: the desktop is shown
   (peeked) and pressing it again restores the windows. Also check that the stock task manager
   (not only helixtasks) behaves the same way; if it does not, the stock widget needs an explicit fill, which is
   outside this commission's file scope.
6. `undo-preview` still restores the original layout, then log out/in for persistence.

## Safety of the live mutation
Every mutating Plasma call must return its own success message; `evaluateScript` reports a thrown error as ordinary
text, so anything else is a failure. If a preview fails at any point, or its readback does not match the plan, the
tool restores the original layout automatically and clears its record only after the readback matches the original.
If that rollback also fails it says so and names the on-disk backup. Plasma settings are backed up to a private
timestamped directory before every mutation (not a transactional snapshot; see above).

## Activity lamps
Order and meaning: LLM, CPU, GPU, no labels; hover names the resource. One small query per lamp every five seconds to
the loopback Netdata child's v2 data API by context: no chart catalogue (4.9 MB here), no discovery, no daemon, no port.

- **CPU**: `system.cpu`, busy time: every dimension except iowait and guest. Rates, not load average.
- **GPU**: `nvidia_smi.gpu_utilization`, the single GPU's utilisation. The desktop shares this GPU (about 2-7% idle),
  so it is deliberately a threshold of 15% with hysteresis.
- **LLM**: `systemd.service.cpu.utilization` for `ollama.service`, percent of one core. **This is a process-activity
  proxy**, labelled as such in the tooltip: Netdata, Ollama and hamLLM expose no in-flight inference signal
  (`/api/ps` is residency; the journal logs only completed requests; the hamLLM usage log is opt-in and
  completion-only). It misses requests shorter than a sample and could miss GPU-bound decoding at low CPU. Observed
  during real inference: GPU 95%, ollama.service about 449% of one core, idle about 0%.
- Look: softly shaded glass beads (drawn directly in each applet): no outlines or rings. Lit = muted celadon with a
  barely perceptible halo; idle = dark smoked glass with a faint highlight; unknown (stale beyond 15 s, missing, error) = a flatter,
  darker, more transparent bead with no highlight. hamStatus's pips use the same beads (celadon / muted amber / muted rosewood /
  smoked glass); its on-demand popup keeps its own styling. Two consecutive samples
  light a lamp; three consecutive samples below the lower band extinguish it. 

`scripts/test-activity-lamps.cjs` runs the same `contents/code/activity.js` the panel imports, against captured
real payloads (active and idle).

## Quiet default state (at rest: launchers, seven lamps, clock, one chevron)
- **Task buttons / state indicators:** the Helix Plasma Style (`scripts/generate-helix-plasma-style.py` regenerates
  `config/plasma/desktoptheme/helix/widgets/tasks.svg` from Plasma's default artwork) draws **no tile and no bottom-edge highlight
  in any state**. The only thing left is a 2 px line along the panel's **top edge**, so it reads as part of the panel and not as
  a decoration of the icon: the focused window gets a muted rosewood line (the scheme's focus colour), a running or minimised one a
  much dimmer neutral line, hover a slightly brighter neutral one, and a launcher that is not running nothing at all. Urgent
  (attention) keeps its own colour. The frame geometry is identical in every state, so nothing moves when focus changes. No
  colours are defined by the style, so the active palette decides them.
- **Icon size:** Plasma sizes task icons in fixed steps (22, 32, 48), so a 32 px box is as close as the infrastructure allows;
  most artwork fills about 28 px of it. A true 26-28 px box would need a custom task widget. The `PanelIcons` setting does not
  reach the task manager (tested, reverted).
- **Tray:** every item except notifications is set to *always hidden* in the system tray's own configuration, which moves it
  into the chevron's drawer (Plasma's standard, themed popup: smooth reveal, dismissed by clicking outside). Notifications stay on
  *automatic*, so unread or urgent ones still surface inline. Items: the 16 plugin entries plus three app icons
  (`steam`, `Heroic Games Launcher_status_icon_1`, `1Password_status_icon_1`). New app icons appear in the drawer when "automatic"
  is their only setting, so a newly installed app can reappear inline until it is added to the list.

  Apply (on panel 2's systemtray; originally `hiddenItems` and `shownItems` were both empty):

      var tray = panelById(2).widgets("org.kde.plasma.systemtray")[0];
      tray.currentConfigGroup = ["General"];
      var known = String(tray.readConfig("knownItems", "")).split(",").filter(function(x){return x.length;});
      tray.writeConfig("hiddenItems", known.filter(function(id){return id !== "org.kde.plasma.notifications";})
          .concat(["steam", "Heroic Games Launcher_status_icon_1", "1Password_status_icon_1"]));
      tray.reloadConfig();

  Restore: `tray.writeConfig("hiddenItems", []); tray.reloadConfig();`. `undo-preview` does **not** touch this setting.
- **Show-desktop and the pager** are plain panel widgets, not tray items, so Plasma cannot place them in the drawer. They are
  left in place. Show-desktop's function also exists as `Meta+D` ("Peek at Desktop") and there is one virtual desktop; retiring
  both at acceptance is an owner decision.

## Remaining work

Not yet done, and not claimable without the attended session:

- The live preview, physical inspection and acceptance on this display; login persistence; rollback exercised for real.
- Validating the LLM proxy and the thresholds against the owner's actual workloads, and tuning them.
- Measuring the panel's own overhead (plasmashell CPU/memory before and after).
- ~~Installing the activity package declaratively~~ Done: `desktop/plasmoids.nix` ships hamStatus, Helix Activity and
  Helix Tasks system-wide. Stale user copies shadow it; retire them once with
  `scripts/plasmoids-adopt-system.sh --apply` (reversible with `--restore`).
- Gaze and Games (#203) are separate and wait for acceptance of this panel.

Keep the estate tracker read-only. Keep the service-health feed the authority and hamStatus its presentation.

> **Resuming?** Read `docs/operation-planes-handoff.md` first: it records the live preview state, the open lamp-rendering defect, backups and the ordered next steps.

## Power knob (hamLife #831, owner decision)

The preview-only Helix Power Knob (`org.alienrobot.helixknob`) belongs in this panel, directly after the jewels and
before the clock. `RIGHT_GROUP` ranks it there, so `panel_order()`, the preview script and `validate_preview` all
agree. It is listed in `PROTOTYPES` too: a preview tolerates it and `undo-preview` removes it. To place it on the
accepted panel, run `python3 scripts/panel-consolidate.py add-knob --accept`. This works only when exactly one
top-right panel holds hamStatus and the package is installed. It takes the on-disk backup, adds the knob once and
moves only the knob. It then reads the panel back: every other widget must keep its id, configuration and order.
If the script errors or the readback fails, a knob the command created is removed again and the removal is
verified. A knob that was already on the panel is moved to its rank by `add-knob`; if that add fails, it is left
where it is and its earlier position is not restored. `remove-knob --accept` takes it out. Both are layout
changes only. See [environment-governor.md](environment-governor.md) for what the knob can and cannot do.

## Retired widgets (owner decision, 15 Dec 2026)

The pager and the show-desktop button are redundant: there is one virtual desktop and the KWin shortcut Meta+D
("Peek at Desktop") already does the show-desktop job. The panel planner retires them.

- **Declarative:** `RETIRED` in `scripts/panel-consolidate.py` is the single declaration. `make_plan` records every
  retired widget (id, type, index and its General configuration) in the plan; nothing else is removed.
- **Meta+D keeps working:** it is a KWin global shortcut (`kglobalshortcutsrc`, group `kwin`, key `Show Desktop`),
  not a panel widget, so removing the widget does not affect it. The planner never writes that setting, and it
  **refuses to retire the widget unless Meta+D is the configured binding** (`require_meta_d`).
- **Reversible:** `undo-preview` (and the automatic rollback after a failed preview) recreates each retired widget
  from the plan with its recorded configuration and puts it back at its original position. Plasma assigns a new
  applet id on recreation, so the rollback check compares retired widgets by type and everything else by id.
  The pre-change on-disk backup of `plasma-org.kde.plasma.desktop-appletsrc` is still taken.
- **Verified offline:** the planner, shortcut guard, plan record and rollback comparison (36 fixtures); the preview
  and undo scripts are syntactically valid. Not verified: the Plasma scripting calls themselves (`remove()`,
  `addWidget(type)`), which need the attended session on the real panel.
