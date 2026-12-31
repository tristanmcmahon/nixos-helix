# Helix environment snapshot and shadow governor

hamLife #831 (DAOT #56), first build ticket and the shadow decision engine. Status: **read-only and shadow only**.
Nothing here writes to hardware, starts a service or listens to a microphone. The GPU knob's actuation path
is a separate change for attended activation (see [the knob](#the-knob-and-its-actuation-adapter-awaiting-attended-activation)).

## Commands

```bash
helix-environment explain                     # live snapshot plus what the governor would do, and why
helix-environment snapshot --json             # versioned JSON (helix-environment.snapshot/v1)
helix-environment explain --json              # {snapshot, decision} (decision is helix-environment.decision/v1)
helix-environment watch --shadow --interval 10   # one line per sample until Ctrl-C; never acts
helix-environment watch --shadow --log        # the same, also appending each sample to the local shadow log
helix-environment shadow-report               # summarise the shadow log: what the governor would have done
helix-environment qualify                     # read-only: ready for knob commissioning / calibration, and why not
helix-environment knob recover                # reconcile after an interrupted knob action (state only)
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
| GPU | one `nvidia-smi --query-gpu` call | Load, temperature, clock, board power, requested/enforced/default/min/max limit, fan duty (not RPM), throttle/clock-event reasons. Unrecognised reason bits are reported as such (Helix idles with `0x400`). Operating state: the P-state in words, memory clock, VRAM use, the driver's averaged board power, the limiters holding the clocks (including the driver-named `reliability` and `board_limit` reasons; on driver 620 `reliability` is the one active at idle, matching `0x400`), and the cumulative power-cap and thermal-slowdown counters. A driver that rejects any of these extra fields gets the base query instead, and the extras read `unavailable` |
| Acoustic proxies | the fan readings above | Every fan's RPM (stopped fans included), as a share of its commissioned top speed where the commissioning report has one, plus the GPU fan duty. **Proxies, not sound**: no microphone is used, and the decision never reads them. `watch` compares samples and reports (in `--json` and `--log` output) fans that start or stop and RPM changes of 300 RPM or more (surges and drops), which are the cycling and surging #831 asks to avoid |
| Power | the readings above | Only measured components are listed, each with source and coverage. Today that is the GPU board alone. **Wall power is unavailable**: Helix has no wall or PSU meter, and wall power is never inferred from a GPU reading |
| Fans | nct6798 hwmon `fanN_input`, `pwmN`, `pwmN_enable`; the commissioning report `~/.local/state/helix/fan-commissioning.json` | Identity comes only from the commissioning report: commissioned channels are "CPU/case role not identified"; excluded channels carry the commissioner's reason. Owners are labelled **inferred**: `pwm_enable=1` on a commissioned channel with coolercontrold active is inferred to be CoolerControl; `5` is inferred to be board firmware; anything else is unknown. An unreadable RPM gives `spinning: null`, not "stopped". GPU fans are reported as firmware-owned duty |
| CoolerControl | `systemctl is-active coolercontrold`; the credential-free `GET /handshake`; with an owner-provided **read-only** token only: `GET /status`, `/modes-active`, `/modes`, `/devices`, `/profiles` and `/devices/{uid}/settings` | **GET only, loopback only.** On coolercontrold 5.1.2 every endpoint except `/handshake` needs authentication. Without a token (the default) the tool reports reachability and reads fan RPM from hwmon. With one, it adds CoolerControl's fan/pump RPM and duty, its temperatures (coolant flagged by label), each channel's applied profile or fixed duty, and the active mode, all labelled **readings**. See [CoolerControl read-only access](#coolercontrol-read-only-access) |
| Owners | the above plus the knob state file | GPU limit owner is the driver default, the owner knob (when its recorded applied limit matches), or an explicitly named unknown external setter |

Values carry `status`: `ok`, `stale` (older than 15 s), `unavailable`, or `unsupported`. Every failed provider
appears under `issues` and in the human view's "Unavailable/stale" block.

## CoolerControl read-only access

The owner decided on a genuinely read-only CoolerControl integration with no cooling write permission. The
reader keeps to that in code, whatever token it is handed:

- `cc_get` is the only function that talks to CoolerControl. It takes no method or body argument, builds only a
  body-less `GET` to `127.0.0.1:11987` and accepts only the paths listed above (`CC_READ_PATHS`, plus
  `/devices/{uid}/settings` for a uid of 1 to 128 characters from `[A-Za-z0-9_-]`; other uids are skipped). It
  never follows a redirect and never uses an environment proxy. Anything else raises before a byte is sent.
- `tests/test-helix-environment.py` has an AST guard. It forbids:
  - a `POST`, `PUT`, `PATCH` or `DELETE` string anywhere in the tool;
  - a `Request` outside `cc_get`, without `method="GET"`, or with a body;
  - `urlopen`, `build_opener` outside module level, and `.open` on anything but `CC_OPENER`, `LOOPBACK` or `os`;
  - `http`, `requests` or `socket` imports, `from urllib… import`, `importlib`, `__import__`, and `getattr` on a
    network or os module;
  - `os.system`, `os.popen`, `exec*` and `spawn*`, and command lines that start with `curl`, `wget`, `nc` or
    similar tools;
  - assignment to `.method`, `.data` or `.get_method`, including class-level overrides;
  - any way to reach CoolerControl around `cc_get`.

  Injected mutants prove each rule fires. At runtime, a fake opener checks every request the live reader sends.
  A backstop also patches both openers and `urlopen` across every fixture. Every request must be a body-less GET
  to an allowlisted path, with credentials only on token reads.
- One budget of 2.5 s covers every CoolerControl read, counted from the start of the provider. Each read's timeout
  is 1 s or whatever is left of the budget, whichever is less (the handshake may take up to 1.5 s). Reads that would
  start after the budget are skipped, not waited for. The hard cap is the snapshot deadline (`DEADLINE_S`, 5 s): a
  provider still blocked at that point is abandoned and its section is marked unavailable.
- A down daemon, a timeout, an answer larger than 8 MB or a malformed answer makes only the CoolerControl readings
  unavailable. A malformed answer never breaks the snapshot or the decision, and the `WRONG_SHAPES` test cases
  prove it.
- The token is read and sent only when `coolercontrold.service` is active and `/handshake` answered `2xx` with
  exactly `{"shake": true}`. Otherwise it is withheld and the snapshot says so. While the daemon is down, another
  local process could listen on port 11987 and collect a token. These checks narrow that window but cannot close
  it: proving who owns the listening socket would need root.
- A `401` or `403` stops the reads at once and is reported ("token rejected"). Nothing is retried.
- The engine may cite these values in explanations (`cooling_readings` in the decision, and a hot CPU names a fan
  reading), always prefixed `reading:` and marked "never acted on". Readings never change a decision: a test
  checks every profile gives the same proposal with and without them. The governor's only variable is still the
  GPU power limit.

**Token (optional, owner action, not configured).** The tool never creates, guesses or reads any CoolerControl
password or session, and it uses no credentials unless the owner provides this file. CoolerControl 5.1.2 supports
read-only access tokens: in its UI, the token dialog has a **Write Access** switch ("When disabled, the token can
only read data"). To enable readings:

1. Open the CoolerControl UI (`helix-monitor cooling`), then Access, then Access Tokens. If a token with Write
   Access on already exists for this purpose, delete it. Create a token with a label such as
   `helix-environment read-only`, **Write Access off**, and an expiry if wanted.
2. Save the token it shows (once) to `~/.config/helix/coolercontrol-readonly.token`, with nothing else in the file,
   then `chmod 600` it. `HELIX_COOLERCONTROL_TOKEN_FILE` overrides the path.
3. Check that the token list shows Write Access **"No"** for it. If it shows "Yes", delete it and start again.

The file must be a regular file (not a symlink; it is opened with `O_NOFOLLOW` and `O_NONBLOCK`) owned by the user
with mode `0600`, and must hold one `cc_...` token. Otherwise it is refused and the reason is shown without the file's contents. The token is sent only as an
`Authorization: Bearer` header to loopback. It is never printed, logged or stored in a snapshot. Delete the token in
the CoolerControl UI to revoke it.

**A token with Write Access is unacceptable under the owner's requirement of no cooling write permission.** The tool
would still send only GETs, but the token itself would grant writes to anyone who could read the file. The tool
cannot see a token's scope, so the owner's check in step 3 is the control.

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

**Gaming priority.** During play the governor yields:

- with the arbiter reporting `gaming`, Adaptive never proposes a reduction. The step it would otherwise model is
  kept in the decision as `shadow_candidate`, for shadow qualification only, and the headline says "Yielding to
  the game". Only a qualified per-game profile (none exists; increment 3) gets past this;
- an automatic reduction made **outside** play (for example local inference at the cap) is handed back the
  moment a game starts (action `yield`), without waiting for thermal settling;
- `watch` lowers its own CPU priority (nice 10), so the shadow watcher never competes with the foreground;
- every decision carries `live`, what a live governor would be allowed to do with it today: `hold`, `withheld`
  (Adaptive is shadow-only), `would hand back first`, or `owner action only` for the knob's profiles.

**Never fight another writer.** Adaptive abstains when the GPU limit is held by an unknown external setter (it is
neither the driver default nor the knob's in-effect change; only replay marks a simulated change as the
governor's own, and live `watch` applies nothing, so there the governor never claims a limit), and while the
arbiter is `draining`, `restoring` or in `error`. An owner override only counts while the knob's own change is in
effect: after a reboot (the limit is volatile) or another setter, it no longer blocks the engine, and the
never-fight rule covers the other setter.

After any (simulated) change the engine waits 120 s for thermal settling before proposing again. Approved caps are
360, 330, 300, 275 and 250 W, clamped to the card's reported range and to the actuation unit's bounds (250 to
360 W). The RTX 5080 reports 250 to 450 W with a 360 W default.

Replay applies accepted proposals to later samples of a trace (the enforced limit, and board power held just
below a binding cap). **Simulated actions cannot establish real savings**; replay only exercises the decision
logic.

## Shadow log and report

`watch --shadow --log [PATH]` appends one compact JSON line per sample (`helix-environment.shadow/v1`) to
`~/.local/state/helix/environment/shadow.jsonl`: time and monotonic time, configuration revision, arbiter and
inferred workload, GPU draw, limits, temperature, load, P-state, limiters and the share of the interval it spent
power-capped (from the driver's cumulative counter), CPU load and Tctl, case temperature, fan RPMs and fan
events, the decision (action, layer, constraint, proposal, shadow candidate, live policy) and the knob mode. No
hardware identity, audio or personal data. The file is appended, never rewritten; past 2 MiB it is renamed to
`shadow.jsonl.1` (one generation), so a 10 s watch writes about 7 MB a day and keeps at most about 4 MiB. Nothing
runs it in the background: it is the owner's foreground `watch`.

`shadow-report [--log PATH] [--json]` summarises both generations: workloads, actions, live policies, proposals,
gaming candidates, fan events, maximum GPU and CPU temperatures, and the mean power-capped share while gaming.
Simulated decisions cannot establish real savings.

## Background shadow logger (`helix.environmentShadow`)

Owner decision, 1 January 2027 (item 4): commission background shadow logging so that autonomous operation can be
judged against actual workstation use. `services/environment-shadow.nix` runs the system unit
`helix-environment-shadow.service`, which runs exactly `helix-environment watch --shadow --log ...` and nothing
else. **It never actuates.** Physical knob commissioning stays attended.

What it records, per sample (`helix-environment.shadow/v1`): use class, sample interval, arbiter and inferred
workload, GPU board power, limits, temperature, load, P-state and limiters, power-capped share, CPU load and Tctl,
case temperature, fan RPMs, GPU fan duty and fan events, and the shadow decision (action, proposal, gaming
candidate, live policy).

- **Use classes:** `game` (the arbiter holds a game lease or is draining for one), `locked`, `idle` (unlocked
  but untouched for 5 minutes, or no graphical session), `interactive`, or `unknown`. They come from the arbiter
  and the owner's logind session (read-only `loginctl show-user` and `show-session`). Logged-out time is
  `idle`. Unverified: whether Plasma Wayland sets logind's `IdleHint`. If it never does, an unlocked but untouched
  session is classed `interactive`, and locking the screen is what separates away time.
- **Acoustic values are proxies.** Every record carries `"acoustic": {"kind": "proxy", "unit": "RPM",
  "measured_level_db": null}`. Fan RPM and duty are never reported as a sound level; no microphone is used.
- **Sampling.** Every 15 s outside games. Fan and GPU thermal changes settle over tens of seconds, and the
  engine needs three consecutive binding samples before it would act, so 15 s resolves a 45 s decision. Inside
  games it samples every 30 s. Play is the most valuable evidence, so the logger does not pause, but each
  nvidia-smi call initialises NVML, so it samples less often. The logger always runs at `Nice=19`, with idle CPU
  and I/O scheduling, `CPUQuota=10%` and `MemoryMax=192M`.
- **Retention.** The log rotates at 4 MiB and keeps 15 generations, so it holds at most 64 MiB (plus one record).
  Generations older than 30 days are deleted. Records are about 1 KB, so 15 s sampling writes about 6 MB a day
  and the size cap covers about ten days (more with time spent in games at 30 s). At the defaults the size cap
  binds before the 30-day age cap. The options are `interval`, `gamingInterval`, `maxBytes`, `keep` and
  `maxAgeDays`.
- **Time weighting.** Each record's `interval_s` is the real time since the previous sample, capped at twice the
  planned interval so that suspend and gaps never count. The report weights every share by it.
- **Failure isolation.**
  - A failed provider blanks only its own section.
  - A failed log write (a full disk) loses that sample, never the logger.
  - The unit restarts on failure every 30 s, at most 5 times an hour, then stops.
  - No other unit requires or wants it (invariant).
  - Its per-sample stdout goes to `/dev/null`; only errors reach the journal.
- **Why a system unit with its own user.** It must run while nobody is logged in and while the screen is
  locked, which is when idle and locked evidence is gathered.
  - It runs as the unprivileged system user `helix-env-shadow`, not the owner. polkit lets only the owner start
    `helix-gpu-power-limit@`.
  - `NoNewPrivileges` and an empty capability set apply, and NVML power-limit changes need root.
  - `ProtectSystem=strict`, `ProtectHome`, `ProtectKernelTunables` (hwmon and sysfs read-only) and
    `DevicePolicy=closed` and `SystemCallFilter=@system-service ~@privileged` apply. Only the NVIDIA control and
    GPU nodes are allowed, and only loopback IP. Loopback reaches CoolerControl, whose write API is protected only
    by its password (as for any local process), so keep the CoolerControl password changed from its default.
  - It can write only its state directory, `/var/lib/helix-environment-shadow` (world-readable logs, no secrets).
  - The owner's fan commissioning report is bind-mounted read-only for fan identity. The knob record is not
    visible to it, so a knob-held limit is logged as an unknown setter and the engine abstains.
  - `tests/invariants/environment-shadow.nix` asserts all of this. `tests/test-helix-environment.py` proves that
    no knob or actuation function is reachable from the watch loop, both statically (call graph) and at runtime
    (booby-trapped functions).

Read the evidence: "would the governor have helped, and what would it have done, during real use?"

```bash
helix-environment shadow-report --log /var/lib/helix-environment-shadow/shadow.jsonl
helix-environment shadow-report --log /var/lib/helix-environment-shadow/shadow.jsonl --json   # per use class
```

For each use class the report gives:
- its share of time;
- how often Adaptive would have acted, and to which caps. During games these are candidates only, because the
  governor yields;
- how often the cap was binding;
- mean GPU board power and the mean watts above the step it would have taken. That is an upper bound on the
  saving; frame-time impact is unmeasured;
- fan events per hour (proxy) and maximum temperatures;
- a verdict. Less than an hour of a class is reported as insufficient evidence.

Disable and roll back:

```bash
systemctl status helix-environment-shadow      # running? (read-only)
sudo systemctl stop helix-environment-shadow   # stop now, until the next boot or switch
# Permanent: set helix.environmentShadow.enable = false; in configuration.nix and deploy.
# The NixOS generation rollback also removes it. Delete the evidence with:
sudo rm -r /var/lib/helix-environment-shadow
```

## Qualification readiness

`qualify [--json] [--require attended-knob|attended-calibration|unattended-calibration]` reads the snapshot, the
deployed unit's properties (`systemctl show`), the deployed polkit rule, the graphical session's lock and idle
hints (`loginctl show-session`) and the knob journal, and reports three verdicts with every blocking check named.
It launches, starts and changes nothing; with `--require` it exits 4 when not ready.

- **Attended knob commissioning:** the RTX 5080; the unit loaded as `oneshot` with `RemainAfterExit=no`; the
  start-only polkit rule deployed; a known limit (the default, or the knob in effect); no interrupted knob action;
  the GPU at least 10 C below the protection threshold; no game.
- **Attended calibration (increment 2):** all of the above, plus the arbiter idle, the GPU idle, verified Quiet and
  Restore actions in the knob journal, and `helix-benchmark` present.
- **Unattended calibration:** all of the above, plus the session locked with 30 minutes of inactivity, and an
  explicit owner commissioning that this tool never assumes, so it is never ready today.

The "knob commissioned" evidence comes from the knob journal, which keeps its last 500 entries; after many
knob actions the original verified entries can roll off, and any later verified Quiet and Restore count again.

## Recovery after an interrupted operation

`knob set ... --apply` persists the prior state and a `pending` marker before starting the unit, so an
interruption (Ctrl-C, a kill, a crash or a systemctl timeout between the start and the readback) never loses what
Restore needs. `knob recover` reconciles it, under the same lock, writing knob state only:

- a pending action from this boot whose target matches a fresh readback is recorded as applied, with the override
  expiry the owner asked for; one whose target does not match is dropped as "did not take effect";
- a pending action from an earlier boot is dropped: the reboot restored the card default;
- a record bound to another card, or a failed readback, reconciles nothing and says so;
- a change that a reboot, suspend/resume or another setter has undone, and an expired override, are reported
  (nothing to undo; the next `--apply` re-captures the current limit as the state to restore);
- an interrupted write's own temporary files (`.knob.json.*`, `.journal.jsonl.*`) are removed, and an unreadable
  `knob.json` is moved aside as `knob.json.unreadable-<time>`, never deleted;
- a pending action whose target does not match is kept for 120 s (a timed-out `systemctl start` kills only the
  client; the job may still land), and one whose limit reads back as unreadable is kept, not reconciled;
- an action that took effect after the owner ran `knob release` stays released, and a marker without an expiry is
  treated as expired;
- with no knob state at all it creates nothing.

`knob status` points at `knob recover` whenever a pending marker is present.

## Fixtures and tests

`tests/fixtures/helix-environment/` holds `base-live-idle.json`, real provider output captured read-only on Helix
on 2026-12-29 with UIDs removed, and **synthetic** scenarios generated from it by `generate.py`: idle, GPU-bound
play, CPU-heavy build, mixed load, missing meter, stale sensors, disconnected CoolerControl, CoolerControl with a
read-only token (`coolercontrol-readonly`: synthetic bodies in the documented shapes of the 5.1.2 API, plus the
real `{"shake": true}` handshake answer), without a token, with a rejected token and with stale readings, hung providers,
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
- a second AST guard keeps every HTTP request GET-only through `cc_get`. A fake opener checks the requests, and
  the CoolerControl token file rules hold (absent means unconfigured; refused unless a regular file, owned, mode
  0600 and token-shaped; never echoed);
- CoolerControl readings show up as readings, flag coolant, go stale with their timestamp, and never change a
  decision;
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

That sample predates the reader, which now probes `GET /handshake`. With no token the line reads
`API reachable (credential-free handshake); access: none: no read-only token configured; ...`. With a read-only
token (synthetic fixture `coolercontrol-readonly`) the output adds:

```text
  CoolerControl mode Quiet (readings only; never written)
  cc nct6798/fan1           1229 RPM   duty 50%; fan1; profile Helix CPU curve
  cc Synthetic AIO/liquid   29.4 C; Liquid; coolant
  cooling readings (shown, never acted on): CoolerControl mode Quiet; coolant Liquid 29.4 C; nct6798/fan1 'fan1' 1229 RPM, duty 50% (profile Helix CPU curve); ...
```

## The knob and its actuation adapter (awaiting attended activation)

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

`--apply` is a thin adapter over the root unit `helix-gpu-power-limit@<NNN|default>.service`
(`services/gpu-power-limit.nix`, nixos-helix #282, merged and deployed; see `docs/gpu-power-limit.md`). Its
contract is **verified** (`ACTUATION_CONTRACT`), from the tree and from the deployed unit on 31 December 2026:

- a root oneshot running `nvidia-smi -i 0 -pl N` for a three-digit N within `helix.gpuPowerLimit.minWatts` and
  `maxWatts` (250 and 360 by default), or the card default for `default`;
- `RemainAfterExit=no`, because `systemctl start` on a still-active instance would be a silent no-op;
- polkit lets the owner `start` it and nothing else;
- no state file, and the limit is volatile: boot (and possibly suspend/resume) restores the default.

The knob test re-reads the unit and the exact polkit rule from the tree on every run and fails if either drifts
from this contract, or if the unit disappears.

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

1. The actuation unit (#282) is merged and deployed, and its contract is verified (above). Confirm on the day with
   `systemctl cat helix-gpu-power-limit@.service` (`Type=oneshot`, `RemainAfterExit=false`).
2. The adapter needs nothing else from the system, so steps 3-5 can run from a checkout of this branch
   (`python3 scripts/helix-environment.py ...`) before it is merged; after merge and switch, use `helix-environment`.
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
