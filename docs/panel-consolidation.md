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

## Remaining work

This candidate is the bounded migration mechanism, not physical acceptance.
Live API behavior and screen geometry have not been tested remotely.
The current panel configuration is not in Git. Do not guess IDs or height.
Qualify the activity lamps using the existing loopback Netdata
child at 127.0.0.1:19999 and its five-second sample cadence. Discover and
qualify chart IDs, freshness, and actual LLM inference semantics; no extra
NVIDIA sampler or daemon. Unknown is distinct from idle. Panel layout
persistence, rollback, resource overhead, and Gaze integration remain
qualification obligations in #201. Keep hamLife read-only.
