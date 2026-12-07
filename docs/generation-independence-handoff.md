# Generation Independence campaign — handoff

> **Historical engineering handoff; superseded after completion on
> 7 December 2026.** Descriptions below of generation 78 as production,
> generation 75 as the *current* golden, unbooted golden entries and
> outstanding promotion work reflect an earlier snapshot. Current
> production is generation 83, and the fully boot-tested permanent
> `helix-golden` is the separately protected generation-82 closure,
> named-profile generation 2. See [the current recovery record](golden-baseline-gen82.md)
> and [closed issue #154](https://github.com/tristanmcmahon/nixos-helix/issues/154).
> Preserve the earlier investigation below as historical evidence.


Status as of 2026-12-07. Written for a fresh LLM/agent with no memory of
prior sessions — everything below is either a direct, verified observation
on this machine/repository, or explicitly marked as not yet verified.
"Believe the machine over the model": re-check live state before acting on
anything here, per the campaign's own first principle.

## Mission

Restore Helix's ability to evolve beyond NixOS generation 75 while
preserving that generation as an independently protected, bootable,
known-good recovery baseline — a safety net, not an operational dependency.
Full original commission (phases, required properties, acceptance matrix,
out-of-scope list) is not reproduced here; it was given verbatim to the
agent that did this work and isn't checked into the repo as a separate
file. The durable, repo-checked-in artifacts from it are listed below.

## Where things actually stand right now (verified)

- **Running and selected system**: generation 78,
  `/nix/store/9wzb8hlgq9pfg18wjff993v8gl9wy6iv-nixos-system-helix-26.05.12400.da6dc0e7b260`,
  built from commit `212dc33` on `main`. Confirmed via
  `readlink -f /run/current-system` and `/nix/var/nix/profiles/system`
  matching exactly.
- **Golden recovery baseline**: generation 75,
  `/nix/store/h5axsr0kjd7037s0acn5y9zvsqy9p68i-nixos-system-helix-26.05.12400.da6dc0e7b260`,
  commit `97ba7c8`. Independently GC-rooted
  (`/nix/var/nix/gcroots/helix-golden-gen75`), has its own permanent
  systemd-boot entry via the named profile
  `/nix/var/nix/profiles/system-profiles/helix-golden`, and a protected Git
  tag `recovery/golden-gen75`. Full provenance, the three-signal
  identification (commit-timing bracket, exact Nixpkgs-revision match,
  incident-doc corroboration), and the mechanism design are in
  `docs/golden-baseline-gen75.md` — read that file before touching
  anything recovery-related.
  - `helix-golden-recovery-status` (installed on generation 78, run it
    directly) reports **WARN**, not PASS: GC root, named profile and store
    path all confirmed OK, but the ESP boot-entry itself has not been
    re-verified with `sudo --verify-boot-entry` since generation 78 was
    activated. Run that before trusting the boot entry is still correct.
  - The golden `helix-golden` boot entry has never actually been *booted
    into* — only its files and metadata have been verified. That's a real
    gap, not a formality: do it before calling Phase 1 fully qualified.
- **Rolling fallback** (`/nix/var/nix/gcroots/helix-known-good`, a
  *different* mechanism, single-slot, overwritten on every
  `helix-deploy-isolated --execute` run): currently points at generation
  75's closure, set correctly by the promotion to generation 78.

## What was done, in order

1. **Phase 0** — protected generation 75 from GC (it had zero durable
   protection; the existing rolling root was stale, pointing at generation
   73). Identified its source commit by three independent signals, not
   assumption. Commits: `e455ceb`.
2. **Phase 1** — built the permanent recovery mechanism using NixOS's own
   named-sub-profile support (confirmed by reading the actual
   `systemd-boot-builder.py`/`systemd-boot` entry-generation logic this
   system runs, not assumed from general NixOS knowledge): a generation
   registered under `system-profiles/<name>` gets a permanent boot entry
   that survives every future regeneration regardless of the main
   profile's rotation. No new daemon. `system/golden-recovery.nix`,
   `scripts/helix-golden-recovery-status.sh`, integrated into
   `helix-health`'s plain report only (not `--check` — a degraded golden
   baseline must never gate ordinary boot, per
   `docs/survivability-contract.md`'s recovery-readiness plane). Commit:
   `93b78aa`.
3. **Phase 2** — diffed generation 75 (`97ba7c8`) against reviewed `main`.
   `profiles/gaming.nix` (the file that caused the 27 November MangoHud
   incident) is byte-identical between the two. The only real differences
   were preserved benchmark tooling and a new regression-test safety gate
   (`tests/invariants/steam-launch-safety.nix`). **Conclusion: no
   demonstrated forward-deployment blocker.** Full evidence is in this
   conversation's history, not a separate doc; the key fact (`git diff
   97ba7c8 main -- profiles/gaming.nix` is empty) is easily re-derived.
4. **Phase 3/5** — qualified and promoted current `main` (`93b78aa`) to
   generation 78 via `helix-deploy-isolated --execute`. One unrelated
   hiccup on the first attempt: `hamology-backup.timer` fired mid-switch
   and failed because hamology's installed unattended helper had drifted
   from its checkout — fixed on the hamology side
   (`hamology-backup --install-unattended`), not a Helix regression, and
   the deploy script's rollback handled it exactly as designed. Second
   attempt succeeded cleanly. Full runtime acceptance matrix passed with
   the owner physically at the machine: Steam, Noita (visible and
   playable — the actual regression from the incident, confirmed fixed),
   Tekken 7 (fresh automatic MangoHud capture), Space Marine 2 (sustained
   session on the battle barge, not combat-stress-tested specifically),
   audio, DualSense controller, no new NVIDIA Xid. Recorded in
   `CHANGELOG.md`. Commit: `212dc33`.
5. **Phase 6** (subsequent Nixpkgs update, to prove repeatable forward
   mobility) — **attempted, currently blocked, not abandoned.** See below.

## Phase 6: current blocker, in detail

Three automated weekly bump PRs exist against `main`, in order of
freshness:

- **#150** (`nixos-26.05.15642.64ac961a07ff`, opened 2026-12-06) — the
  current canonical candidate per the automation's own policy; its PR
  body explicitly names #145 and #136 as superseded ("close them once
  this one is merged"). **Not yet attempted.** Try this one next, not
  #136 or #145.
- **#145** (`nixos-26.05.15358.2ced669bc364`) — **attempted, failed for a
  real, specific reason, unrelated to Helix's own config.** Building the
  actual production closure (not the reduced `check.sh --full` closure,
  which excludes emulation and would never catch this) fails:
  `rusty-v8-150.4.0`'s build invokes Google's `gn`, which errors inside
  V8's own bundled toolchain definitions
  (`build/toolchain/gcc_toolchain.gni:413`, triggered while generating an
  unrelated `clang_ppc64` toolchain stanza) — a `gn`/vendored-V8-build-file
  version mismatch in this specific Nixpkgs point release. Cascades
  through `deno` → `yt-dlp` → `mpv-with-scripts` → `helix-rpcs3` (the
  emulation profile) → the whole system closure, since NixOS closures are
  all-or-nothing. **Do not try to patch this** — it's an upstream Nixpkgs
  packaging bug in V8/gn, well outside this campaign's scope (and outside
  reasonable scope generally). Pick a different revision instead.
- **#136** (`nixos-26.05.14979.94c3211b0ee8`) — partially attempted:
  merged with current `main` cleanly, `check.sh` (quick) passed. **The
  real production closure was never built** — the owner asked to stop
  before that step. Unknown whether it has the same `rusty-v8` problem or
  a different one or none at all.

**A genuine false alarm along the way, worth knowing about if it recurs**:
early in Phase 6, two concurrent `nix-build` invocations (my own
`check.sh --full` and a separate direct production-closure build, started
at the same time against a freshly-fetched Nixpkgs revision) appeared to
hang for 7+ hours with zero forward progress and no active builder
processes — looked exactly like a deadlock. Stopping both and re-running
one at a time immediately produced real, fast progress (reached the actual
`rusty-v8` failure within under an hour). Root cause not fully confirmed,
but strongly looks like lock/eval-cache contention from running two
`nix-build` processes concurrently against a brand-new, not-yet-locally-cached
Nixpkgs tree. **Build one candidate closure at a time, not two in
parallel**, at least for a Nixpkgs revision this machine hasn't built
against before.

Separately, this session's own build attempts were *also* slowed for
hours (not stuck, just starved) by `nix.daemonCPUSchedPolicy = "idle"` —
a deliberate repo setting ("local builds must never starve interactive
work") — while the owner was actively gaming. That's expected behavior,
not a bug; don't "fix" it.

**Recommended next step for Phase 6**: fetch PR #150, merge current `main`
into it (its branch predates today's commits), run `check.sh`, then build
the *actual* full production closure (`nix-build '<nixpkgs/nixos>' -A
system`, not just `check.sh --full`) one build at a time, then diff with
`nvd` against `/run/current-system`. If it builds clean, it still needs
the same live runtime acceptance matrix as Phase 3 before any promotion —
a clean build is necessary, not sufficient.

## Hard constraints that applied throughout, and still apply

- **No sudo access for the agent.** Every privileged step (creating GC
  roots, the named profile, regenerating the bootloader,
  `helix-deploy-isolated --execute`'s actual switch) was prepared in full
  by the agent and *run by the human owner*. Don't assume you can execute
  these yourself; hand over exact commands.
- **Activation/promotion always needs explicit owner approval** — this
  was true for every `switch`, every reboot, and would be true for
  promoting a future Phase 6 candidate too.
- **Do not touch**: `/home/tristan/Projects/nixos-helix-deploy`,
  `/home/tristan/Projects/helix-steam-probe`,
  `/home/tristan/Projects/nixos-helix-hamstatus`, or the checked-out PR
  worktree at `/home/tristan/Projects/nixos-helix-pr149-review` — all
  independent, unrelated, in-progress work. Also open right now, also not
  to be touched without being asked: PR #149 (draft, hamology-related NAS
  backup retirement) and PR #148 (draft, a separate blocked experiment
  about Noita/MangoHud and an unresolved GPU/Xid regression attribution —
  a different investigation from this campaign, don't conflate the two).
- **Never remove generation 75** or its protection mechanisms "because a
  newer generation works." Replacing the golden baseline requires explicit
  owner authorisation, recorded in `docs/golden-baseline-gen75.md`.
- Keep the NVIDIA `620.70.06` pin unless evidence says otherwise (none of
  the Phase 6 candidates touch it — all three bump PRs leave `nvidia:
  620.70.06` unchanged in their own summary tables).
- Out of scope for this whole campaign, not just "not done yet":
  autonomous/unattended deployment, automated hardware-qualification
  infrastructure, Hamology architectural changes, flakes/Home Manager
  conversion. Don't start designing any of that.

## Quick orientation for picking this back up

```bash
cd ~/Projects/nixos-helix
git log -1 --oneline                          # confirm main hasn't moved
helix-golden-recovery-status                  # confirm gen75 still protected
readlink -f /run/current-system               # confirm still gen 78
gh pr view 150                                 # the current Phase 6 candidate
```

Read `docs/golden-baseline-gen75.md` for the full recovery-mechanism design
and provenance before touching anything in `system/golden-recovery.nix` or
the GC roots/profiles it describes.
