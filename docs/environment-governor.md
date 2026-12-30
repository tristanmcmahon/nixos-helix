# Helix environment snapshot and shadow governor

hamLife #831 (DAOT #56), first build ticket and the shadow decision engine. Status: **read-only and shadow only**.
Nothing here writes to hardware, starts a service or listens to a microphone. The GPU knob's actuation path
is a separate change for attended activation (see [the knob](#the-knob-and-its-actuation-adapter-awaiting-review-and-attended-activation)).

## Commands

```bash
helix-environment explain                     # live snapshot plus what the governor would do, and why
helix-environment snapshot --json             # versioned JSON (helix-environment.snapshot/v1)
helix-environment explain --json              # {snapshot, decision} (decision is helix-environment.decision/v1)
helix-environment watch --shadow --interval 10   # one line per sample until Ctrl-C; never acts
helix-environment explain --profile quiet     # evaluate another profile, still shadow
helix-environment replay tests/fixtures/helix-environment/trace-gpu-play.json   # offline replay
helix-environment knob status                 # the knob view: mode, watts, headroom, override, why
helix-monitor environment [args]              # the same, from the existing monitoring entry point
```

It is an on-demand foreground command in `services/monitoring.nix`, not a daemon. `watch` repeats one bounded
sample in the foreground; it adds no unit, timer or persistent polling. Every provider has its own timeout
(3 s) and the snapshot has an overall deadline (5 s, `--deadline`), enforced with daemon threads so a hung
provider can neither stall the output nor delay exit. A live snapshot normally takes well under 0.2 s.

## What it reads, and how much it covers

| Section | Source (read-only) | Coverage and honesty rules |
|---|---|---|
| Workload | `/run/helix-resources/status` and `systemctl is-active helix-resource-arbiter` ([resource arbitration](resource-arbitration.md)) | Status is `stale` if the arbiter daemon is not active. Inference (idle, light, cpu-heavy, gpu-bound, gpu-heavy, mixed, gaming-*) uses CPU and GPU load and whether the GPU is at its cap; `unknown` without load signals |
| CPU | Netdata child `system.cpu` 10 s average (existing poller, via a proxy-free loopback opener), else a 0.25 s `/proc/stat` delta; busiest core from a 0.25 s per-core `/proc/stat` delta; k10temp Tctl/Tccd1; cpufreq; CPU PSI (optional) | Package power is **unavailable**: RAPL `energy_uj` is root-only on this kernel and Netdata does not collect it. It is never estimated |
| GPU | one `nvidia-smi --query-gpu` call | Load, temperature, clock, board power, requested/enforced/default/min/max limit, fan duty (not RPM), throttle/clock-event reasons. Unrecognised reason bits are reported as such (Helix idles with `0x400`, which this tool does not name) |
| Power | the readings above | Only measured components are listed, each with source and coverage. Today that is the GPU board alone. **Wall power is unavailable**: Helix has no wall or PSU meter, and wall power is never inferred from a GPU reading |
| Fans | nct6798 hwmon `fanN_input`, `pwmN`, `pwmN_enable`; the commissioning report `~/.local/state/helix/fan-commissioning.json` | Identity comes only from the commissioning report: commissioned channels are "CPU/case role not identified"; excluded channels carry the commissioner's reason. Owners are labelled **inferred**: `pwm_enable=1` on a commissioned channel with coolercontrold active is inferred to be CoolerControl; `5` is inferred to be board firmware; anything else is unknown. An unreadable RPM gives `spinning: null`, not "stopped". GPU fans are reported as firmware-owned duty |
| CoolerControl | `systemctl is-active coolercontrold`; an unauthenticated `GET /health` | Every CoolerControl endpoint, including GET, needs authentication on this version. The tool uses **no credentials**: it reports reachability (`401` means reachable, authentication required) and reads RPM from hwmon instead. A read-only CoolerControl access token is a later option |
| Owners | the above plus the knob state file | GPU limit owner is the driver default, the owner knob (when its recorded applied limit matches), or an explicitly named unknown external setter |

Values carry `status`: `ok`, `stale` (older than 15 s), `unavailable`, or `unsupported`. Every failed provider
appears under `issues` and in the human view's "Unavailable/stale" block.

## Shadow policy engine

`decide()` is pure: the same snapshot, profile and settling history give the same decision. It proposes at most
**one** change to **one** variable (`gpu.power_limit_w`), by priority:

1. **Hardware and thermal protection.** No GPU telemetry, a stale or missing GPU temperature, GPU at or above
   83 C, or an active hardware/thermal slowdown inhibits optional GPU control. The card's own protection is never
   competed with. A card whose limit range does not overlap the approved caps is refused.
2. **Owner override.** Stock (the card's default), Restore (the limit recorded before the knob first changed
   it), Manual, or any unexpired knob override wins. Automation never retakes it silently; only release or the
   displayed expiry ends it.
3. **Interactive and gaming targets.** Balanced and Quiet select fixed caps. Their caps (330 W and 300 W) are
   **provisional and uncalibrated** until increment 2 nominates them from measured FPS (at least 97% and 90% of
   baseline). Target FPS abstains: no qualified live frame-time source exists yet.
4. **Noise and energy (Adaptive, opt-in, shadow only).** Abstains unless workload confidence is at least medium.
   Two independent guards follow:
   - the workload: idle, light, CPU-heavy, gaming-light and gaming-cpu-limited are not GPU-limited, which gives
     "CPU build warming the case. GPU below its cap. Leaving GPU alone.";
   - binding: the proposed lower cap must actually bind, meaning board power is at least 10 W above that step in
     3 consecutive samples. A software power-cap event alone never counts.

   A game counts as CPU-limited when one core is at 90% or more while the GPU is below 90%. That catches
   main-thread-bound games whose total CPU is low. The signal is a 0.25 s per-core `/proc/stat` delta. Without it,
   a game with the GPU below 90% has low confidence and Adaptive abstains. Without a qualified frame-time source it
   never models more than one step (its floor is the provisional Balanced cap), because it cannot see frame-time
   pressure in order to recover.

After any (simulated) change the engine waits 120 s for thermal settling before proposing again. Approved caps are
360, 330, 300, 275 and 250 W, clamped to the card's reported range and to the actuation unit's bounds (250 to
360 W). The RTX 5080 reports 250 to 450 W with a 360 W default.

Replay applies accepted proposals to later samples of a trace (the enforced limit, and board power held just
below a binding cap). **Simulated actions cannot establish real savings**; replay only exercises the decision
logic.

## Fixtures and tests

`tests/fixtures/helix-environment/` holds `base-live-idle.json`, real provider output captured read-only on Helix
on 2026-12-29 with UIDs removed, and **synthetic** scenarios generated from it by `generate.py`: idle, GPU-bound
play, CPU-heavy build, mixed load, missing meter, stale sensors, disconnected CoolerControl, hung providers,
nothing available, a CPU-limited game (one core saturated, GPU 72% at 215 W, transient software power-cap event), a
busy GPU below its cap, and CPU-heavy work while the GPU draws near its cap (to test each Adaptive guard alone). It
also has 30-second replay traces of a CPU-bound build, GPU-bound play and a CPU-limited game.

`tests/test-helix-environment.py` (run by `scripts/checks/static.sh`, about a second, no subprocess, network or
sysfs) checks among other things that:

- the CPU-bound build trace and the CPU-limited game trace never recommend a GPU cap reduction;
- each Adaptive guard (workload, binding) holds on its own, and low confidence abstains;
- the GPU-bound trace proposes exactly one step (360 to 330 W), only after binding is sustained for 3 samples, and
  then settles, so the first test is not vacuous;
- an AST allowlist finds no filesystem write, no non-read-only `systemctl` and no `nvidia-smi` setter anywhere in
  the tool, and the guard catches injected mutants;
- hung providers are cut off at the deadline (1 s in the test) and mark only their own sections unavailable;
- stale or missing safety signals and thermal protection inhibit every automatic profile;
- an owner override holds until released or expired, and caps clamp to the reported range.

## Sample output (live Helix, 2026-12-29 21:25 NZDT, idle, read-only; excerpt)

```text
Workload   arbiter idle; inferred idle (medium confidence: CPU 9%, busiest core 12%, GPU 4%, GPU below its power cap)
CPU        9% load (busiest core 12%), Tctl 74.4 C, CCD 64.5 C, 3409 MHz, PSI some 0.02%
GPU limit  requested 360 W, enforced 360 W, default 360 W, range 250 W-450 W; events unrecognised_0x400
Power      GPU board 29 W via nvidia-smi --query-gpu power.draw (coverage: GPU board only); CPU package UNAVAILABLE; wall UNAVAILABLE
  nct6798/fan1     1194 RPM   manual (software-written duty); owner: CoolerControl (inferred: commissioned channel in manual duty); commissioned motherboard fan; CPU/case role not identified
  nct6798/fan5     3781 RPM   firmware Smart Fan IV; owner: board firmware (inferred from pwm mode); excluded by commissioning: 3802 RPM is protected as a high-speed auxiliary
Cooling    coolercontrold active; API reachable; authentication required (no credentials used, read-only probe)
Shadow [adaptive]: Helix idle. GPU below its cap. Leaving GPU alone.
  abstaining: workload idle: a GPU cap reduction would be ineffective here
```

## The knob and its actuation adapter (awaiting review and attended activation)

```bash
helix-environment knob status [--json]              # mode, requested/enforced/measured W, headroom, override, why, undo
helix-environment knob set quiet                    # DRY RUN: prints the unit it would start; writes nothing
helix-environment knob set quiet --apply --expires 90   # attended only: apply, with a 90-minute override
helix-environment knob set manual --watts 275 --apply
helix-environment knob set restore --apply          # back to the limit recorded before the knob's first change
helix-environment knob set stock --apply            # the card's own default (helix-gpu-power-limit@default)
helix-environment knob release                      # end the override in state only; the limit is unchanged
helix-environment knob forget                       # clear the knob record (state only)
```

The knob is an **owner override, separate from the shadow engine**: the engine only proposes, and nothing runs
the adapter except an explicit `knob set ... --apply` typed or hotkey-bound by the owner.

`--apply` is a thin adapter over the separately owned root unit `helix-gpu-power-limit@<NNN|default>.service`
(nixos-helix branch `gpu/power-limit-profile`, another session's work; **not part of this change and not yet
merged**). Its contract is **assumed** until that unit lands and is reviewed:

- a root oneshot running `nvidia-smi -i 0 -pl N` for a whole-watt N within `helix.gpuPowerLimit.minWatts` and
  `maxWatts` (250 and 360 by default), or the card default for `default`;
- `RemainAfterExit=no`, because `systemctl start` on a still-active instance would be a silent no-op. The knob
  test checks this as soon as the unit file is in the tree;
- polkit lets the owner `start` it and nothing else;
- no state file, and the limit is volatile: boot restores the default.

Until the unit exists, `--apply` fails at `systemctl start` (recorded as `failed`) and changes nothing.

The adapter itself never sets a limit. On `--apply`, holding an flock on
`~/.local/state/helix/environment/knob.lock` so that `set`, `release` and `forget` never race, it:

1. refuses:
   - Adaptive and Target FPS (shadow only);
   - an unapproved Manual cap or a non-positive or non-finite `--expires`;
   - a missing GPU, a card other than the RTX 5080, or a limit range that misses 250-360 W;
   - more than one NVIDIA GPU;
   - a record bound to a different card, or a record with no device binding (`knob forget` starts afresh);
2. reads the current limit and the card identity with `nvidia-smi -i 0`, the same index the unit uses. The
   identity is stored only as a salted SHA-256 prefix, never the UUID. If the read fails, nothing is changed;
3. records the previous owner state in `knob.json`, the one state the CLI, applet and hotkeys share. It records it
   on the knob's first change, and again whenever the knob's own change is no longer in effect (a reboot or another
   setter), so Restore returns to the true previous state. Because the limit is volatile, every record carries the
   kernel boot id (`/proc/sys/kernel/random/boot_id`). A record or pending marker from another boot is never in
   effect, even if the watts happen to match, and an unreadable boot id refuses. Restore refuses when the knob is not in effect, because
   the current limit already is the owner state;
4. **before acting**, saves that state with a `pending` marker and journals the request with outcome `pending`;
5. runs exactly `systemctl start --no-ask-password helix-gpu-power-limit@<NNN|default>.service`;
6. reads back `power.limit,enforced.power.limit` and the identity, and records one outcome:
   - `verified`;
   - `readback mismatch`;
   - `unverified` when the readback failed;
   - `unknown` when systemctl timed out after 30 s;
   - `failed` when systemctl refused.

   For `unverified` and `unknown` the `pending` marker stays, and the next command reconciles it against the
   readback. Exit status: 0 only for a dry run or `verified`; 3 when applied but not verified; 1 for refusals and
   errors;
7. appends to `~/.local/state/helix/environment/journal.jsonl` (bounded to 500 lines). All writes use unique
   temporary files and an atomic rename.

An override lasts until release or its displayed expiry; expiry ends the override in state only and never
silently changes the limit (automation is shadow only). If the card's limit no longer matches the knob's record,
for example after a reboot, `knob status` marks the knob NOT IN EFFECT and the owner shows as the driver default.

**KDE control (prototype).** `plasmoids/org.alienrobot.helixknob` shows mode, requested and enforced watts,
measured GPU board draw, headroom, override status, why and undo, by running `helix-environment knob status
--json`. It polls every 5 seconds while its popup is open and every 60 seconds otherwise, because each call
takes a full read-only snapshot. Its profile buttons run `knob set <mode>` **without** `--apply` and show the plan.
`desktop/plasmoids.nix` ships it with the other Helix panel applets (owner decision: the knob goes in the Helix
panel). It sits directly after the jewels (hamStatus and the activity lamps) and before the clock (`KNOB` in
`RIGHT_GROUP`, `scripts/panel-consolidate.py`). An existing panel gets it from an attended
`python3 scripts/panel-consolidate.py add-knob --accept`. That takes the usual on-disk backup, moves only the knob,
reads the panel back and removes the knob again if the readback differs. `remove-knob --accept` takes it out.
Shipping or placing the applet enables no unit and applies no limit. Activation stays the attended steps below,
and the applet stays preview-only until a separate, reviewed change. Hotkeys are KDE custom shortcuts the owner binds to the same
CLI (for example Meta+Alt+Q for `helix-environment knob set quiet --apply --expires 120` and Meta+Alt+R for
`helix-environment knob set restore --apply`), so all three share one state file.

### Attended activation (owner steps, in order)

1. Review, merge and attended-activate the actuation unit PR (`gpu/power-limit-profile`) on its own terms. Then
   check it with `systemctl cat helix-gpu-power-limit@.service`: it must be `Type=oneshot` with
   `RemainAfterExit=no`, and polkit must allow the owner `start` only. The knob test searches the whole tree for a
   definition of `helix-gpu-power-limit@` and enforces these as soon as one exists. If the unit differs from the assumed
   contract (for example `RemainAfterExit=yes`), stop and adjust the adapter, using `restart` only if polkit allows
   it. Then change `ACTUATION_CONTRACT` from `assumed` to `verified` in a reviewed commit.
2. Merge the read-only snapshot PR, then this one. No service, timer or configuration import is added by either.
3. Outside a game: run `helix-environment knob status`, then `helix-environment knob set quiet` (a dry run: check
   the printed unit). Then run `helix-environment knob set quiet --apply` and expect `"verified": true` and a
   readback of 300 W. Confirm independently with
   `nvidia-smi --query-gpu=power.limit,enforced.power.limit --format=csv`.
4. Run `helix-environment knob set restore --apply` and expect a verified 360 W. Then run
   `helix-environment knob set stock --apply` and expect a verified 360 W via `@default`.
5. During a real game, from a hotkey or a second terminal, apply Quiet, then Restore. Check that the game keeps
   focus and does not restart, and that the readback is verified.
6. After the rebuild that ships the applet, place it: `python3 scripts/panel-consolidate.py add-knob --accept`
   (attended; `remove-knob --accept` undoes it). If a user copy in `~/.local/share/plasma/plasmoids` shadows it,
   run `scripts/plasmoids-adopt-system.sh --dry-run`, then `--apply`. Its buttons still only preview: they print
   the plan, never apply.

Rollback: `helix-environment knob set stock --apply`, or a reboot, since the limit is volatile. The NixOS
generation rollback removes the unit and polkit rule. Deleting `~/.local/state/helix/environment/` forgets the knob
state.

## Later steps: design and qualification plan (not started)

None of this is authorised yet. Each step needs owner scheduling, attended operation and arbiter admission.

**Calibration (increment 2).**

1. Qualify the Cyberpunk 2077 built-in benchmark on the installed Proton and game version: launch, actual
   settings, a fresh result identity, completion and clean exit. Compare a headless run with normal presentation
   before relying on it. Never kill an owner session, never inject Steam-wide, and prove normal launches still
   work (see the [MangoHud incident](mangohud-incident-2026-11-27.md)). `helix-benchmark gpu` is the existing
   harness; its save-dependent capture is not a substitute for the built-in benchmark.
2. Warm to thermal steady state. Run at least three samples per cap (360, 330, 300, 275, 250 W), vary order, and
   repeat the baseline at the end to report drift. Record the generation, driver, game, Proton, resolution, caps,
   sync, DLSS and frame generation, plus `helix-environment snapshot --json` before and after each run. Use
   frame-time-derived 1% lows and p99 from MangoHud summaries, never minimum FPS.
3. Nominate Balanced (at least 97% of baseline FPS) and Quiet (at least 90%) and replace the provisional
   `PROFILE_CAPS`. Validate on a second, different workload before generalising.

**Acoustics.** Microphone only in an explicitly enabled, visibly indicated, time-bounded session; local processing,
no stored or transmitted audio; fixed position, orientation and gain; ambient floor first; relative levels against
matched baselines unless calibrated. Fan RPM, duty and the engine's explanations remain labelled proxies until
then.

**Shadow evaluation.** Run `helix-environment watch --shadow --json` during real sessions and keep the JSON lines
privately; each line holds the snapshot and the decision. `replay` currently takes raw provider samples (the
fixture format); recording raw samples from live sessions for replay is a follow-up. Only after review:
supervised Adaptive trials, GPU power only.
