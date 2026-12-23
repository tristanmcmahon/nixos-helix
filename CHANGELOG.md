# Changelog

Release notes for Helix. Operating guides live in `docs/`.

## v0.3.0-beta.1

Release target: `v0.3.0-beta.1`. This is a **beta release candidate**
until the exact release commit passes Helix's local
`scripts/check.sh --full` gate and the post-deployment desktop smoke check.
See [the release qualification record](docs/beta-1-release.md).

### What makes this beta

- **Generation-independent recovery is physically qualified.** The
  post-NAS-migration generation-82 closure (`ln8f9sb...`) was first booted
  through the separate `helix-golden-next` entry, then promoted to
  `helix-golden` named-profile generation **2** and booted again using
  `nixos-helix-golden-generation-2.conf`. Both boots returned successfully
  to normal production. The permanently pinned GC root, boot entry,
  kernel/initrd, store closure and profile passed
  `helix-golden-recovery-status --verify-boot-entry`.
- **Production advances independently of recovery.** Normal production
  generation **83** (`xjcam46...`) passed post-reboot
  `helix-health --check`; booted, running and selected closure paths
  agreed after the final golden return. Recovery stays at the separate
  known-good gen82 closure. Historical gen75 GC protection and source
  tag remain available; no old protections were deleted.
- **Backup ownership was corrected.** The physically tested recovery
  system reports the retired Helix-owned `hamology-backup.timer`
  `not-found`. Infernalnexus independently owns NAS backup scheduling,
  while Helix's separate encrypted Restic timer remains enabled.
- **Deployments are gated.** `helix-deploy-isolated` validates reviewed
  `origin/main`, builds and test-activates, checks runtime health,
  records a protected known-good closure, then switches with an attempted
  rollback on failure. Repository CI covers static checks and evaluation;
  a full local gate and real-machine checks are separate release evidence.
- **Daily-driver acceptance is grounded in actual use.** Prior production
  qualification exercised Plasma, the RTX 5080, audio, DualSense,
  Steam, playable Noita, Tekken 7 and Space Marine 2. Current-beta
  greeter/locker and Steam/Noita smoke results must be recorded against
  the beta candidate; earlier testing must not silently stand in for them.

### Known limits accepted for Beta 1

- A total-NAS-loss recovery and independent off-NAS decryption/restore
  drill remain **unqualified**. The golden NixOS boot path is not a
  substitute for separately recoverable data and credentials.
- NVIDIA 620.70.06 is specifically qualified locally but the upstream
  Xid 109 incident remains monitored. Future Nixpkgs/driver updates
  need their own evaluation and hardware acceptance; the pending
  Nixpkgs bump PR #150 is excluded from this release.
- Passive MangoHud logging is qualified for Vulkan/Proton titles.
  OpenGL/Noita automatic instrumentation remains intentionally off;
  Noita itself is expected to launch normally.
- A greeter/locker QML binding-loop warning was observed during
  pre-beta development of the newer overlay. Recheck real login,
  lock/unlock, restart and shutdown behaviour before tagging;
  do not claim the warning fixed without evidence.
- Phase 4 validation-suite consolidation and full disaster-recovery
  drills remain future work, not evidence already delivered.

## v0.3.0-alpha.8

Release target: `v0.3.0-alpha.8`

Qualified on Helix generation 72 on 2026-11-09: production activation and
post-reboot `helix-health --check` passed on NVIDIA 620.70.06, and the boot
journal contained no NVIDIA Xid or CTX SWITCH TIMEOUT.

A later post-reboot check on 2026-11-21 reported
`Helix runtime health: PASS`, Ghostty `async-backend = epoll`,
`procs_blocked=0`, and I/O PSI `full avg10=1.86`. This confirms the observed runtime baseline, **not**
the separate full release closure gate. Run `check.sh --full` on Helix
before creating the release tag.

Qualified on Helix generation 78 on 2026-12-06 (commit `93b78aa`), closing
out the Generation Independence campaign's Phase 3: `helix-deploy-isolated
--execute` test-activated, health-checked, registered and switched cleanly
(closure diff: only `helix-golden-recovery-status` added, +7.1KiB). Live
runtime acceptance confirmed by the owner: Steam, Noita (visible, playable —
the specific regression from the 27 November incident), Tekken 7 (with a
fresh automatic MangoHud capture), Space Marine 2 (sustained session on the
battle barge), audio and the DualSense controller all normal, no new NVIDIA
Xid. Generation 75 remains the protected golden recovery baseline
(`docs/golden-baseline-gen75.md`) independently of this promotion; it was
not touched, removed or relied upon.

### Changed

- NVIDIA 620.70.06 is now the explicit production driver for the RTX 5080,
  pinned from the exact upstream artifacts qualified in the Xid 109 experiment.
  Galactic Racer, previously a reliable CTX SWITCH TIMEOUT reproducer on
  595.71.05, completed about an hour of clean gameplay with no NVIDIA Xid.
  An invariant prevents future Nixpkgs bumps from silently dropping the pin;
  the upstream bug remains monitored rather than declared universally fixed.

### Added

- `helix-deploy-isolated` provides an attended route to deploy a reviewed
  `origin/main` from an independent worktree, even when the main checkout
  contains uncommitted work or is on another branch. It leaves that working
  tree untouched and protects the previous qualified closure before
  activation. See `docs/operations.md`.
- Performance-evaluation tooling and a recorded baseline were added under
  `scripts/bench-evaluations.py` and `docs/performance-evaluation-20261121.md`.
- `helix-benchmark` (`helix.benchmark`, on by default): lightweight,
  on-demand self-benchmarking for raw CPU compute (`sysbench`), GPU (`vkmark`,
  plus a real-world Cyberpunk 2077 FPS capture via MangoHud if it's
  installed), local LLM inference (`deepseek-r1:8b` tokens/sec through
  Ollama), and a quick system health snapshot. See `docs/benchmarking.md`.
- Zed now follows the Helix Graphite theme rotation: every login, `helix-theme`
  merges the current theme's surfaces, borders, text, accent/success colour
  and error/warning into Zed's `experimental.theme_overrides` setting (kept
  on top of its built-in "One Dark" theme), the same way it already merges
  GTK settings. `helix-zed-agent-setup`'s `agent_servers` key is untouched.

### Fixed

- Ghostty now uses `async-backend = epoll` in its repository-managed
  baseline. The high kernel I/O-wait readings observed earlier are absent
  after a fresh launch and reboot; `docs/benchmarking.md` records why the
  observations are **not** a controlled io_uring-versus-epoll A/B.
  The full desktop release check also validates the installed configuration,
  not just the source.
- `helix-benchmark profile` accepts both known Nix `path-info --json`
  shapes and opts in to `nix-command` for that read-only query instead
  of changing system-wide experimental features.
- The nightly backups after waking from suspend: a resume fires every
  `Persistent` backup timer missed while asleep, a few seconds before Wi-Fi
  has reconnected, so `hamology-backup` failed every time. Both backup units
  now wait up to three minutes for the NAS before starting (`helix-wait-for-nas`)
  and then run once. They deliberately do not restart on failure: a start
  limit counts starts, not run time, so a run that fails slowly would retry
  forever and never raise its alert (`tests/invariants/core.nix` keeps it so).
  The NAS mount's start-limit is unchanged until a failure log shows which
  unit latches.

### Deliberately excluded

- Experimental recovery/survivability drafts #121–#124 were closed without
  merging. Their proposed retention, update-transaction, declarative
  plasmoid, and archive-sealing changes are **not** included in this alpha.
- The newer Nixpkgs bump proposed by #120 is still a separate open PR.
  This release candidate retains the pin in `nixpkgs.json`:
  `nixos-26.05.12400.da6dc0e7b260`.

## v0.3.0-alpha.7

Release target: `v0.3.0-alpha.7`

### Added

- Heroic and `helix-fallout-london-setup`: the script prepares install and
  prefix directories on a data SSD and points Heroic at them, so Fallout 4 and
  Fallout London (both GOG) can be installed there from Heroic.
- A weekly `Nixpkgs bump` workflow proposes each new 26.05 release as its own
  pull request with a summary of the versions that matter on Helix; it never
  closes, deletes or overwrites anything. Enable "Allow
  GitHub Actions to create and approve pull requests" once.
- Failure alerts: the nightly backups and weekly Nix maintenance raise a
  desktop notification when they fail, and each login reports failures that
  happened while logged out (`helix.failureAlerts`).

### Changed

- Helix backups live beside the NAS's own service archives in its `data/backups`
  (`helix-restic`, `helix-reinstall`), and the nightly restic repository keeps
  the two newest snapshots, like the NAS's own archives (reinstall sets are still
  kept until removed by hand). Move the existing backups once first
  (`docs/backup.md`).
- The dev shell provides `ssh-keygen`, so `check.sh` runs the reinstall
  restore test anywhere.
- Nix builds run at idle CPU priority, so large local builds no longer make
  the desktop, games or local models stutter.
- Nixpkgs pin moved to `nixos-26.05.11150.825e2028c29b`: kernel 6.18.53 to
  6.18.55; the NVIDIA driver (595.71.05), Mesa, Plasma, Node and SQLite are
  unchanged.
- Release CI is manual-only, and the `--full` gate runs on Helix before
  tagging (#95). #95 blamed the CUDA and MAME closures; the run log shows the
  hosted job timed out compiling OpenClaw's bundled-SQLite Node.js, which no
  binary cache provides.
- OpenClaw's bundled-SQLite Node.js skips Node's own test suite, and the
  gateway build now fails if its Node links a SQLite older than 3.51.3.
- The `--full` closure-command checks share one helper that reads each
  closure once; the Ghostty menus share one chooser.
- Plasma now carries an explicit performance baseline, force-applied every
  login alongside the theme rotation: animations off, no login splash, the
  Blur compositor effect off, KWin tearing allowed
  (helps fullscreen Steam/gamescope), and Baloo file indexing disabled.

### Removed

- Hyprland: never used, and an optional second session cost its own theme
  startup helper, exit prompt, and Waybar/Mako/Fuzzel/swaybg assets across the
  theme pipeline and checks. Plasma is now the only session; recoverable from
  Git history if wanted again.

### Fixed

- `helix-theme`'s login autostart has been failing every boot since at least
  2026-09-27 (`app-helix\x2dtheme@autostart.service`, "No schemas installed"):
  `gsettings-desktop-schemas` is never installed, so the unguarded
  `gsettings set org.gnome.desktop.interface …` calls aborted the whole
  script under `set -e` before reaching the KDE block below them — taking
  the Breeze colour/decoration/wallpaper application and the new Plasma
  performance keys down with it. Those three calls are now best-effort
  (`|| true`), matching the rest of the script's style for non-critical
  live-apply steps; the GTK settings.ini merge remains the real mechanism
  and never depended on gsettings.
- With Infernalnexus offline the nightly backup ended as a silent dependency
  failure, never marked failed; it now runs, fails and raises an alert.
- The `--full` gate's desktop checks: the Hyprland theme helper and the
  Ghostty profile validation; `check.sh` now names any failing check (#94).

## v0.3.0-alpha.6

Tagged on 2026-10-03 at `6abaaf3`. The `--full` gate passed on Helix once #94
corrected two stale checks; that change touched only the check scripts.

### Operator notes

- **Nixpkgs is pinned** in `nixpkgs.json`. The root channel is no longer used.
  Update with `./scripts/bump-nixpkgs.sh` in a pull request; `helix-update`
  now fast-forwards to reviewed `main` (on `main` only) and builds its pin.
- **Backups**: create the restic password once (see `docs/backup.md`) and keep
  a copy in 1Password. Never regenerate it after the first backup.
- **Removed**: Zen Browser, the local Prometheus/Grafana history (history now
  lives on the Infernalnexus Netdata parent; `/var/lib/prometheus2` and
  `/var/lib/grafana` can be deleted by hand), and the dormant ChatGPT package.
- **Unfree software** is allowed by name in `configuration.nix`; a new unfree
  package fails evaluation until it is listed.
- **Reinstall tools** run through `./scripts/helix-reinstall.sh`.

### Added

- Claude Code and its Zed agent adapter, `helix-zed-agent-setup`, and
  `CLAUDE.md` (#84).
- Nightly restic backups to Infernalnexus (#87, #88).
- `helix.<feature>.enable` options for every feature, with a test that disables
  them all (#86).
- `CHANGELOG.md`, `vendor/sources.json` with `scripts/vendor-sync.sh` (#87).

### Changed

- Ghostty: eight profiles (Tide, Dusk, Sand and Frost added); new splits,
  tabs and windows get a random profile; `ghostty-theme` recolours the current
  surface on demand (#93).
- Host facts live in `config/helix.nix`; repeated patterns in `lib/helix.nix`;
  the reinstall scripts read the same facts (#86, #92).
- Themes render from `config/theme/palettes.nix` and explicit templates; Fuzzel
  menus now follow the theme (#86).
- The health gate is generated from each feature's critical units (#86).
- Netdata is a lightweight streaming child; Ollama uses flash attention with an
  8-bit KV cache (#90, #91, #92).
- Login applies the theme once; rebuilds no longer re-pull Ollama models; zram
  tuning; at most 20 boot entries (#89).
- `--full` evaluates once and no longer repeats evaluation invariants (#86, #92).

### Fixed

- OpenClaw: Node with bundled SQLite, a writable runtime config copy, and a
  read-only `.git`/editor config inside its sandbox (#84, #85, #86).
- The `--full` release gate (broken since #74), the Ghostty profile reset at
  login, `helix-update` channel handling, and documentation drift (#86).
- SSH from Ghostty splits, tabs and new windows sends `xterm-256color` again,
  fixing Backspace/Delete on mister and Infernalnexus; it regressed with the
  per-surface colours, and an invariant now guards it (#93).
- The reinstall preflight and install procedure use the Nixpkgs pin (#93).

## v0.3.0-alpha.5

Release target: `v0.3.0-alpha.5`

Alpha 5 is a substantial workstation checkpoint after Alpha 4. The most
important operational change is that **Helix now uses the Pi-hole on
`infernalnexus` as its normal system DNS resolver**.

### Important DNS behaviour change

Helix enables:

```nix
helix.networking.pihole = {
  enable = true;
  address = "192.168.1.8";
};
```

NetworkManager still owns DHCP addresses and routes, but DHCP-provided DNS is
ignored while this option is enabled. `192.168.1.8` is the sole configured
system resolver and there is deliberately no public fallback resolver that can
silently bypass Pi-hole.

This is a Helix-only change. Router and LAN-wide DHCP DNS remain unchanged.

Runtime qualification completed on 2026-09-26:

- Pi-hole on `infernalnexus` passed its NAS-side deployment/acceptance checks.
- Direct DNS queries from Helix to `192.168.1.8:53` succeeded.
- Private DNS records for `home.alienrobot.org` and
  `sonarr.home.alienrobot.org` resolved correctly through Pi-hole.
- ordinary Helix system DNS resolved `home.alienrobot.org`.
- trusted HTTPS to `https://home.alienrobot.org/` passed through DSM ingress
  to the loopback landing-page backend.

Rollback is explicit: set `helix.networking.pihole.enable = false` and rebuild,
or switch to the previous NixOS generation.

### Other Alpha 5 highlights

Since Alpha 4, Helix has also gained:

- a local-only Prometheus/Grafana hardware-monitoring stack with long retention,
  NVIDIA/SMART/node exporters, CoolerControl integration, and guarded fan
  commissioning;
- a substantially expanded repository-owned Graphite theme family, per-session
  theme rotation, and Ghostty profile/surface selection;
- declarative local Ollama operation on the games NVMe with a five-model
  baseline, a 32K context setting, and an explicit model refresh helper;
- NAS-first console emulation plus a separate hamCade arcade integration,
  keeping read-only NAS ROM policy and local writable state while making
  arcade/MAME ownership explicit;
- repository-owned OpenClaw integration and a pinned first-party package;
- workstation lifecycle tooling including `helix-health`, `helix-update`,
  improved rebuild output, memory-pressure policy, storage helpers, and stronger
  system invariants;
- broader automated validation, including dedicated emulation CI and additional
  configuration/invariant tests;
- a repository architecture cleanup that splits the validation suite and system
  invariants by domain, decomposes the emulation profile, centralizes
  Infernalnexus host/SMB facts, and hardens `helix-health` / `helix-update`;
- tiered CI: routine PR checks evaluate configuration and invariants without
  rebuilding CUDA/MAME, while `scripts/check.sh --full` remains the explicit
  release gate for the complete workstation closure.

### Pi-hole ownership boundary

Pi-hole container lifecycle remains owned by the NAS-service repository. Private DNS and
ingress policy live in the network-policy repository. This repository owns only Helix's client-side
resolver selection.

That separation is intentional:

```text
NAS service    -> deploys/runs Pi-hole
network policy -> private DNS names + DSM ingress policy
nixos-helix    -> chooses Pi-hole as Helix's system resolver
```

### Validation

Before switching Alpha 5:

```bash
./scripts/dev-shell.sh --run './scripts/check.sh'
./scripts/rebuild.sh dry-build
./scripts/rebuild.sh test
```

Full closure validation remains available explicitly:

```bash
./scripts/dev-shell.sh --run './scripts/check.sh --full'
```

Hosted Release CI is manual-dispatch only; release branch maintenance does not
automatically start the expensive closure build. Routine pull-request CI stays
on the quick validation/evaluation gate.

Resolver checks on the activated generation:

```bash
cat /etc/resolv.conf
getent ahostsv4 home.alienrobot.org
curl -fsS -o /dev/null https://home.alienrobot.org/
```

The configured resolver should be `192.168.1.8`, and
`home.alienrobot.org` should resolve to `192.168.1.8`.

After real-hardware validation:

```bash
./scripts/rebuild.sh switch
```

Alpha 5 remains an alpha: the repository deliberately keeps some subsystem
qualification work open, notably sustained NAS SMB testing and the evolving
emulation workflow. Those are documented operational limits rather than hidden
release blockers.

## Earlier releases

`v0.3.0-alpha.4`, `v0.3.0-alpha.3`, `v0.2.0` and `v0.1.0` are recorded as Git
tags; see their commit history.
