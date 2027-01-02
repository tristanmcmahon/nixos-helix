# hamSteam

hamSteam keeps the Steam library on `helix` useful without treating the SSDs as bottomless storage. It discovers the live Steam/storage layout, ranks eligible games, preserves explicit removals, assigns I/O-sensitive titles to NVMe, balances the SATA filesystems, and treats configured free-space reserves as hard limits.

The steady-state model is **capacity first**, not a fixed game count:

- if a filesystem is below reserve, hamSteam first uses safe spare space elsewhere and then evicts the lowest-retention inactive games until every reserve is restored;
- capacity evictions return to the candidate pile and are **not** added to the explicit-removal graveyard;
- when capacity is healthy, the highest-ranked safely placeable pile titles become automatic Steam `INSTALL` actions;
- downloads are queued in one batch; hamSteam then waits for each completed install and requests a download-only Steam Cloud refresh;
- ordinary cosmetic/churn-heavy moves are secondary and are never performed by the quiet service.

## Steam Deck profile

Steam Deck is a separate first-class profile and does **not** reuse Helix policy
or runtime state. Its template lives in
[`profiles/steamdeck`](profiles/steamdeck) and the bootstrap script creates a
dedicated `~/.config/hamsteam-deck` root.

The Deck profile is intentionally selective: automatic candidates must be Valve
**Verified**, advertise **full controller support**, have a verified critic
score of at least **80**, and fit within a **25 GiB** install ceiling. Ranking is
80% critic score and 20% size efficiency, so equally good smaller games rise.
Generic Linux likelihood and playtime do not influence Deck ranking.

Bootstrap from Desktop Mode:

```bash
bash scripts/steamdeck-bootstrap.sh
hamsteam-deck fetch-metadata
hamsteam-deck fetch-critics
hamsteam-deck plan
```

The Deck storage backend discovers Steam's real internal/additional library
paths and their live free space. It does not look for Helix filesystem labels,
and only the Deck profile allows Steam storage on the machine's root-backed
internal filesystem. The ordinary repository-root `hamsteam.toml` continues
to use the existing Helix storage and safety rules unchanged.

See [profiles/steamdeck/README.md](profiles/steamdeck/README.md) for the full
workflow.

## Normal use

On Helix, do **not** install hamSteam with `pip`. The `nixos-helix`
configuration runs this checkout directly with Nix's Python, so a successful
`git pull --ff-only` updates both the interactive program and the quiet service.
Run the public interface from the checkout as:

```bash
python3 ./hamsteam.py plan
python3 ./hamsteam.py apply
python3 ./hamsteam.py status
python3 ./hamsteam.py doctor
```

When hamSteam is installed as a Python package on a non-NixOS system, the same
intentionally small interface is exposed as:

```bash
hamsteam plan
hamsteam apply
hamsteam status
hamsteam doctor
```

`hamsteam plan` produces a fresh read-only capacity plan and report. Nothing
changes in Steam until `hamsteam apply` is explicitly confirmed. Apply
re-checks action-relevant live state, topology, exact installed
sizes/locations, active Steam writes, destinations and the final reserve
projection before doing anything. It narrates uninstalls and moves, queues all
selected downloads, waits for each to become fully installed, and asks Steam to
refresh that title's local saves from Steam Cloud. Set
`balance.cloud_sync_after_install = false` to retain queue-and-exit behaviour.

`status` reports live reserve pressure, Steam activity and the saved-plan
state. `doctor` verifies configuration, topology, target writability, Steam
discovery and the saved-plan schema. Both support `--json`.

The command finds `hamsteam.toml` in the current directory, the source
checkout, or `${XDG_CONFIG_HOME:-~/.config}/hamsteam`. Set `HAMSTEAM_ROOT` or
pass `--root` after the subcommand to choose it explicitly:

```bash
hamsteam plan --root ~/Projects/hamSteam
hamsteam apply --root ~/Projects/hamSteam --plan ~/Projects/hamSteam/hamsteam-balance-plan.json
```

For source-checkout compatibility, `python hamsteam.py`, `python -m hamsteam`
and the old `balance`/`balance --apply` forms continue to work. Legacy
maintenance commands remain accepted but are deliberately absent from public
help. Network metadata refresh and `fio` benchmarking are never triggered by
the four public commands or by the service.

Every actionable JSON document declares schema
`hamsteam.capacity-plan`, version `2`. Apply rejects legacy, malformed or newer
unknown plan versions and requires a freshly generated plan instead.

## Quiet maintenance service

hamSteam provides the quiet maintenance **program** through the separate
installed entry point:

```bash
hamsteam-maintain
```

`python hamsteam.py service` remains a compatibility form.

On Helix, service lifecycle belongs to `nixos-helix`, not this repository. `nixos-helix/services/hamsteam.nix` declares and enables the `hamsteam-maintain.service` and `hamsteam-maintain.timer` user units, including schedule, resource priorities and migration away from the earlier hand-installed repo symlinks. Do not install or maintain separate unit files from this checkout.

The timer wakes roughly every four hours with jitter. The common healthy run is intentionally cheap: mount discovery plus Steam manifests/runtime state, with recursive shader/workshop/compatdata sizing skipped. A full planner pass occurs only when Steam state changed, capacity pressure exists, work is pending, or the configured daily audit is due.

The service has stronger brakes than the interactive CLI:

- it never launches/wakes Steam;
- it exits silently while Steam is downloading/updating;
- it exits silently while a Steam-launched game is running;
- it will not overlap another service run;
- it automatically applies only capacity evictions, required capacity rebalances, high-confidence policy removals, and safely selected backfill installs;
- ordinary housekeeping moves are left for interactive review;
- successful no-op runs produce no process output; only actual maintenance summaries and errors reach the journal.

The NixOS-owned user unit runs at `Nice=19`, `CPUSchedulingPolicy=batch`, `IOSchedulingClass=idle`, and minimum cgroup CPU/IO weights. The timer defaults to roughly four-hour opportunities with jitter; richer audits default to once per 24 hours in `hamsteam.toml`.

Useful service commands after the `nixos-helix` configuration is active:

```bash
systemctl --user status hamsteam-maintain.timer
systemctl --user start hamsteam-maintain.service
journalctl --user -u hamsteam-maintain.service
```

## Storage/ranking policy

Policy lives in [`hamsteam.toml`](hamsteam.toml). Important current rules:

- automatic candidates must have `play_hours > 10`;
- scored desirability is 60% normalized critic score + 40% log-scaled playtime;
- install and retention priority adjust that score by Linux likelihood: unknown is neutral, native/Platinum rises, and Borked/known-unplayable falls;
- missing critic data is not treated as zero quality;
- SATA is the default; NVMe requires credible I/O/latency benefit;
- existing placement affects churn decisions but is not sacred;
- NVMe and SATA keep a 10% live minimum-free reserve;
- an override with `protect = true`, or one naming the specialist Hams that depend on it (`dependents = ["hamLout"]`, which implies protection), is immune to every automatic path: capacity eviction, capacity relief, ordinary tier optimisation (promote, demote, SATA rebalance, forced re-pin) and policy uninstall. This is enforced when planning and again, against the live overrides, immediately before apply. If only protected titles could relieve a drive, the reserve stays unresolved for the owner. The one exception is an attended owner move: `hamsteam plan --move APPID --to ROLE` writes a separate one-action plan (`hamsteam-owner-move-plan.json`, valid for six hours) that you apply with `hamsteam apply --plan`. It refuses a title with dependents unless you pass `--acknowledge-dependents`, refuses a move against a `force_tier` pin (change the pin first), and the quiet service never applies it. Fallout 4 (hamLout) and Skyrim SE (High Hrothgar) are declared this way in `overrides.toml`; the Hrothgar NGVO workspace on SSD_A is not a Steam library, so hamSteam never touches it, and `[balance.reserve_gib]` holds its space;
- `[balance.reserve_gib]` holds extra free space on one drive for non-Steam work (for example `SSD_A = 150.0` for a mod campaign). It raises that drive's live reserve, so capacity relief clears room and backfill never refills it. With `[balance.reserve_workspace]` (`SSD_A = "/mnt/helix_ssd_a/data/hrothgar"`), the reservation shrinks by what that folder already occupies, so filling the workspace never causes pressure against other games;
- Ollama/operational/patch-staging budget reservations remain part of desired-layout planning;
- active/running/downloading titles and uncertain eligibility decisions are preserved;
- explicit user removals remain in `removed-games.json` and are excluded from automatic return.

Linux evidence is refreshed explicitly, so normal planning and quiet maintenance remain network-free:

```bash
hamsteam fetch-linux
hamsteam plan
```

The compatibility refresh is deliberately limited to installed titles plus historical titles that already have enough size/metadata evidence to be real backfill candidates; it does not crawl every AppID in account history. Installed titles are refreshed first and progress is visible. The cache uses auditable `linux_compatibility` overrides first, then ProtonDB summaries, then native Linux support from Steam Store metadata as a fallback. Actual compatibility reports can therefore outweigh the mere presence of a native depot. Missing evidence scores neutral rather than being treated as failure. The resulting 0–100 likelihood score and adjusted install priority are written into plans and reports and are used both for backfill selection and capacity-eviction ordering. A medium/high-confidence Borked result blocks automatic backfill, but community evidence alone never uninstalls an existing game; that still requires capacity pressure or an explicit high-confidence override. Steam-managed Proton/Linux runtimes, anti-cheat runtimes and shared redistributables are preserved as system components rather than ranked as games.

Durable game-specific knowledge belongs in `overrides.toml`, for example:

```toml
[appid.123]
eligibility = "DEAD"
eligibility_confidence = "HIGH"
eligibility_reason = "Mandatory service permanently retired."

[appid.456]
linux_compatibility = "WORKS"

[appid.789]
duplicate_family = "Example definitive edition"
edition_decision = "REDUNDANT"
eligibility_confidence = "HIGH"

[appid.1011]
io_sensitivity = "HIGH"
io_confidence = "HIGH"
reason = "Continuously streams a dense open world."
```

## Safety model

Every run uses structured `lsblk --json` and `findmnt --json` discovery. The physical disk containing `/` is forbidden in its entirety. Planning refuses missing/read-only/rotational targets or unexpected topology. Machine capacities, device identities, mountpoints and Steam library paths are discovered rather than configured.

hamSteam never edits Steam manifests, game directories, filesystems, mounts, partitions, NixOS configuration or Ollama directly. All mutating operations go through Steam client console commands (`app_uninstall`, `app_move`, `app_install`, and the download-only `cloud_sync_down`).

Capacity plans are replay-safe in the important sense: harmless filesystem counter drift does not invalidate a plan, but changed affected games, changed topology, active Steam writes or a newly unsafe reserve projection do.

The final apply gate re-simulates the exact action sequence. No move or install
may cross its destination's reserve at any intermediate step, and every target
must satisfy its configured reserve in the final state.

## Development checks

```bash
python3 -m compileall -q hamsteam hamsteam.py tests
python3 -m unittest discover -s tests -v
python3 -m pip install .
hamsteam --help
```

## Runtime files and privacy

Runtime snapshots, caches, service state, graveyard data and machine-readable live plans are ignored by git. Reports can contain account-local playtime, device UUIDs, mountpoints and installed-game state; do not publish regenerated reports casually.
