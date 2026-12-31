# Helix environment snapshot and shadow governor

hamLife #831 (DAOT #56), first build ticket and the shadow decision engine. Status: **read-only and shadow only**.
Nothing here writes to hardware, starts a service or listens to a microphone. The GPU knob's actuation path
is a separate change for attended activation (see [Actuation](#actuation-separate-change)).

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

After any (simulated) change the engine waits 120 s for thermal settling before proposing again. Approved caps are
360, 330, 300, 275 and 250 W, clamped to the card's reported range and to the actuation unit's bounds (250 to
360 W). The RTX 5080 reports 250 to 450 W with a 360 W default.

Replay applies accepted proposals to later samples of a trace (the enforced limit, and board power held just
below a binding cap). **Simulated actions cannot establish real savings**; replay only exercises the decision
logic.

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

## Actuation (separate change)

The knob's `--apply` path is a thin adapter over the separately owned root unit
`helix-gpu-power-limit@<NNN|default>.service` (nixos-helix branch `gpu/power-limit-profile`), which polkit lets the
owner start. It is reviewed and activated separately; this change contains no actuation code.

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
