# Helix resource arbitration — gaming-first phase 1

Status: enabled in the shipped configuration (`helix.resources.enable = true`), matching what has run on Helix since a test
activation on 2026-12-15 18:17 NZDT and what the owner's engineering factory requires (it starts work only when `helix-resources status` is
`idle`). A reboot or a deploy without this setting removes the arbiter. Observed live: status `idle` gating the factory. NOT yet
observed live: a real gaming preemption (no gaming event has been recorded), so preemption latency and restore remain
unqualified on the physical host. Helix owns the policy, not hamLLM or hamComp.

## Contract

Desktop and foreground gaming take precedence over all local inference.
Explicitly requested inference also yields during a game. Autonomous work is
lowest priority. GPU access is controlled by stopping the entire local Ollama
server, not by claiming CUDA scheduling priority. CPU and RAM are arbitrated
only by stopping whole workloads when a game starts (the hamComp worker and
compile, and any preemptible slice such as Helix CI); their own cgroup limits
apply the rest of the time. Fine-grained CPU, RAM and I/O sharing during a
game is not attempted.

Enable for an attended test configuration with:

    helix.resources.enable = true;

For strict pre-launch protection, set the Steam game's launch options to:

    helix-game %command%

Or run a native/emulated game with:

    helix-game executable arguments

The wrapper holds a shared flock for the lifetime of the foreground command,
including while alt-tabbed. Concurrent wrapped games can coexist. It waits
for the root arbiter to confirm that the hamComp worker and Ollama are stopped
before starting the game. If the handoff cannot be confirmed it exits 75
rather than silently launching into contention. Launchers that detach must
wrap the actual foreground process instead.

The arbiter also polls owner processes for SteamAppId and a limited set of
known emulators/game executables. This is best-effort detection, not a
pre-launch guarantee; unknown non-Steam games need the explicit wrapper.
A detection false positive defers inference rather than harms a game.

The root-owned gaming inhibitor prevents systemd from starting Ollama again
while playing. The root gate defers hamComp ticks. On release, the arbiter
restores Ollama if it was running before gaming; hamComp resumes on its
existing timer, not by replaying a killed inference request. The model loader may repeat its normal start-time tag checks after restoration.
The runtime restoration intent survives arbiter restarts. Direct clients receive connection
failure while the local server is stopped; transparent queuing is not provided.

Status: helix-resources status (idle, draining, gaming, restoring, error).

hamComp's unattended compile (`helix.hamcomp.compile`, off by default; Helix
enables the service, and the timer only after the owner's attended first run):
with it enabled the daemon runs with `--compile`, queues a stop of
`hamcomp-compile.service` (without waiting; its SIGTERM is immediate) as soon as
gaming is detected, and ignores processes inside that unit's cgroup when it looks
for games, so the headless smoke of a game the compile just built can never look
like the owner playing.
Preemptible slices (`helix.resources.preemptibleSlices`, passed as a
repeatable `--preempt-slice NAME`; empty by default): when gaming is detected,
after the gaming inhibitor is in place and before the compile stop and the
Ollama drain, the daemon queues `systemctl stop --no-block` for each listed
slice that is running. Everything in the slice is stopped and gaming is
published without waiting for it; a slice that is not loaded reads inactive
and is left alone. A slice query or stop that fails or times out is logged and
never blocks the handoff: the compile stop and Ollama drain still run, and the
next one-second tick asks again. Nothing is restarted on release: the slice's own scheduler
starts work again once the status is `idle`. Units in a preemptible slice
should carry `ConditionPathExists=!/run/helix-resources/gaming` so nothing
restarts them during a game. Helix CI (`helix.ci.platform`, docs/helix-ci.md)
uses `helix-ci.slice`. Its processes run under system or dynamic uids, never
the owner's, so game detection never mistakes them for a game. With no slice
listed, the daemon's command line and behaviour are unchanged
(`tests/test-resource-arbitration.py` pins the previous call sequence).
Journal: journalctl -u helix-resource-arbiter.
A critical health check still requires the arbiter to be active, and only
accepts an intentionally inactive Ollama during confirmed gaming state.

## Attended qualification (required before enabling in production)

- Run repository static fixtures, Nix evaluation and build with feature enabled.
- Confirm the owner and root can hold/read the lease and the worker cannot
  change its inode or root-owned state. Verify existing hamComp containment.
- With inference active, launch a wrapped game; record worker stop, Ollama
  stop, freed VRAM in nvidia-smi and launch latency. Verify a new API request
  and systemd start cannot restart the server.
- With a game running, force a scheduled tick and verify deferral. Alt-tab,
  run a second wrapped game, then exit one; inference must remain unavailable.
- Exit the last game, verify the daemon and model access recover and the next
  tick progresses. Repeat with an initially stopped Ollama.
- Restart the arbiter mid-game and verify restoration intent and the lease.
- Test Steam detection separately, including false positives and games launched
  outside Steam. Compare frame-time and VRAM against the no-inference baseline.
- Check health during gaming and after release; test failure paths, then return
  to the previously qualified generation if anything is wrong.

No boot, EFI, golden recovery, GC, vendor snapshot or NAS data changes are
required. A privileged operator can override systemd policy; this is workload
arbitration, not a security boundary against the owner.

## Admission probes and lease contention

`helix-resources admit` and the daemon both test the lease with a non-blocking exclusive lock. A running game holds it shared for its whole life, so persistent failure means gaming. Failure for a few milliseconds only means someone else (a probe, the daemon's own scan) held it. Both sides now retry for about a quarter of a second before concluding that a game holds the lease, and `admit` does its slow checks (status file, unit state) before touching the lease so a probe holds it for an instant. Before this change roughly one probe in nine was denied on an idle machine, and a probe could make the daemon declare gaming and stop Ollama under a running inference.

Consequences, measured by independent review (concurrent probes, real separate-process shared holder): with 4 to 64 probes hammering the lease, the old daemon declared gaming on 87-97% of its attempts and denied 84-96% of probes; the fixed daemon declared gaming 0 times in about 2,000 attempts and denied 0 probes. No probe admitted while a shared lease was held. Detecting a real game now takes up to 0.25 s longer (worst case about 1.25 s from launch plus the time to stop Ollama). A probe burst lasting longer than the whole retry window could in principle still cause one spurious stop; that is fail-safe for gaming. GPU contention is prevented by the launcher ordering (`helix-game` waits for the published `gaming` state with Ollama inactive), not by `admit`.
