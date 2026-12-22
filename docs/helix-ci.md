# Helix CI (Operation Captive Power)

Helix CI is planned to run routine CI for two of the owner's private
repositories in disposable Cloud Hypervisor microVMs on Helix, side by side
with hosted Actions. Every
VM has no network device, a read-only Nix-built root and a RAM-backed work
area. This page covers **increment 1**, the guest image and the recipe
registry (**build only**: no unit is installed, no VM is booted, and nothing
talks to GitHub), and **increment 3**, the host platform (below), which is
imported but **disabled by default** (`helix.ci.platform.enable = false`).

The design and the independent security review are kept outside this
repository. Increment 1 folds in the review findings listed below.

## Files

| File | Purpose |
|---|---|
| `ci/guest.nix` | NixOS guest module: no networking, no logins, no setuid wrappers, user `ci`, the supervisor unit. |
| `ci/image.nix` | Builds the guest. `nix-build ci/image.nix` gives `vmlinux`, `initrd`, `root.erofs`, `cmdline`, `recipes.json`, `ci-uid` and `audit.txt`. |
| `ci/recipes.nix` | The recipe registry: `suite-a` and `unit-b`, each bound to a repository by numeric id. |
| `ci/supervisor.py` | Guest-side supervisor (root): input verification, runner pins, lock-down, steps as `ci`, the result record. |
| `ci/test-runner.py` | Trusted unittest runner baked into the image (collect and run modes, counts on a pipe). |
| `ci/audit.py` | Closure audit run as a build dependency of the image. |
| `ci/result-format.md` | Kernel command line, input disk, result disk and record formats. |
| `tests/invariants/helix-ci-image.nix` | Evaluation-time invariants (registered in `tests/system-invariants.nix`). |
| `tests/test-helix-ci-supervisor.py` | Offline supervisor and runner fixtures (run by `check.sh`). |

`check.sh` evaluates the invariants and runs the fixtures. `check.sh --full`
also builds the image, and with it the closure audit.

## What the image guarantees, and how it is checked

| Property | Mechanism | Checked by |
|---|---|---|
| No secrets | No credential is configured. The audit is a shape detector over every closure file and every initrd member: no secret-shaped file name, private-key block (except 12 published gnutls self-test keys, pinned by hash) or GitHub-token-shaped value. It cannot prove absence in an arbitrary encoding; the guarantee is that nothing configures a credential. | `ci/audit.py` (build) |
| No owner paths | Nothing references the owner's home, the NAS or game mounts, Helix CI host state or the host configuration. | `ci/audit.py` (build), invariant (no host filesystems) |
| No networking | No interfaces, DHCP, wireless, networkd, NetworkManager, resolver or ssh daemon; no `ip=` parameter; dhcpcd, NetworkManager and sudo are forbidden closure dependencies. | invariant (eval), `system.forbiddenDependenciesRegexes` (build), `ci/audit.py` (build) |
| No setuid or setgid binaries | `security.enableWrappers = false`, `security.wrappers = {}`, no sudo or polkit; no file in the closure has a setuid or setgid bit. | invariant (eval), `ci/audit.py` (build) |
| An unprivileged test user | `ci` has uid and gid 1000, no groups, a locked password and no login. Steps run through `setpriv --no-new-privs` with an empty capability bounding set, in a cgroup with `memory.max` (guest RAM minus 384 MiB), no swap and `pids.max` 4096 that is killed after every step; the supervisor has `OOMScoreAdjust=-1000`. Only guest root can open the result disk and the marker port. | invariant (eval), fixtures |
| A small kernel surface | The stock pinned kernel (never compiled here; KVM and netfilter are modules in it, not built in). The guest carries only 12 modules (virtio, erofs, autofs4, loop, efivarfs, and overlay, which the erofs-backed `/etc` of the perlless profile mounts with; the supervisor does not use it); the supervisor disables module loading and io_uring before any step, and turns user namespaces off unless the recipe needs them. Unprivileged BPF, perf and ptrace are restricted. | `ci/audit.py` module allow-list (build), invariant (eval) |

## Recipes and the test-count floor

Each recipe pins its repository by name and numeric id, the `.github/workflows`
trees whose hosted CI it reproduces, `reviewedRunnerBlobs` (git blob ids for
the files that decide how tests are found, run or counted) and `mustBeAbsent`
(`conftest.py`, `setup.cfg`, `sitecustomize.py` and `usercustomize.py`, at
the root and under `tests/`; the two `customize` files are only read from
site directories, so they are listed for completeness, not as a demonstrated
vector), and `stdlibShadowFree`: directories that discovery puts first on
`sys.path` in the trusted runner, where no entry may shadow a module in
`sys.stdlib_module_names` (`json.py`, `tempfile.pyc`, `unittest/`, an
extension module) and no `__init__` may be anything but source (review
H-B). Any mismatch refuses the job before candidate code runs, and the
result is `action_required`. `timeoutSec` bounds the whole recipe;
`cpuFloorUsec` lets the host tell starvation from a real timeout (M8;
initial values, calibrated in Phase 5). A step can also execute a pinned
file through `{runner}`, which is written from its pinned blob into a
root-owned directory, never from the checkout; no recipe needs that now.

- `suite-a` runs the image's trusted runner: a collection-only count,
  then a serial run with `CI=1` that reports runs and skips on its pipe. It
  does not run the repository's parallel `scripts/run-suite.sh`, which
  hosted CI uses, so skips are counted and no repository script is the
  runner (review M-B). Phase 5 compares the two. It needs user namespaces
  for its bubblewrap tests.
- `unit-b` runs the image's trusted runner (collect, then run) and
  `compileall`, matching its hosted workflow. No user namespaces.

Skipped tests never count towards the floor, an empty collection fails, and
a run in which every test was skipped fails. `minTests` is the declared floor. The dispatcher (increment 4) will use the
larger of the floor and the latest trusted default-branch count. Whether to
credit tests a pull request deletes is left to the owner (review M11): the
floor is an accident detector, not a security control.

## Property 13, restated honestly (review B3)

The design's restatement, verbatim:

> The owner's property reads: "Candidate code must never be able to manufacture its
> own successful CI result." It cannot be fully satisfied by any executor that runs
> candidate tests in-process, including GitHub-hosted runners.
>
> Helix CI attests to these facts, and candidate code cannot forge them:
> - repository R at commit S, with tree T and workflows tree W;
> - runner files equal to the reviewed blob IDs;
> - recipe P in image I;
> - the host-enforced timeout;
> - the reporting identity.
>
> **Helix CI does not attest that the tests are honest.** Code under test can make
> its own test run report success:
> - by monkeypatching the test runner;
> - by generating trivial tests;
> - if it reaches guest root, by forging the result record. This is assumed cheap.
>
> The test-count floor detects accidents. It is not a security control.
>
> **The backstop.** Test honesty rests on two things:
> - **independent review and owner acceptance**;
> - **an independent hosted run at the exact head before every merge, automated
>   merges included**.
>
> The owner must accept this restatement explicitly.

In this increment, the collected-count match, the skip rule and the trusted
runner's report pipe catch accidents and naive fixtures. They do not stop a
deliberate liar: the pipe is inherited by the test process, and test code
runs inside the runner's process. Refusing stdlib-shadowing names stops a
checkout from replacing the runner's own modules by name, but not a test
that patches them after import.

## Review findings this increment addresses

- **B2 and H1 (supervisor side).** The input is a git bundle on a raw disk.
  The host never checks out a candidate tree. The guest clones the bundle as
  `ci` with hardened git, then guest root verifies S and T from the raw
  commit object, with replace objects off (`GIT_NO_REPLACE_OBJECTS=1` and
  `core.useReplaceRefs=false`, each sufficient alone and each tested; bundled
  `refs/replace/*` are not imported) and shallow or grafted input refused, then writes them to the
  marker port before any candidate code runs. The host side is increments 2
  and 4.
- **M-A (markers).** `HELIX-CI-BOOT`, `HELIX-CI-INPUT` and
  `HELIX-CI-SECOND-BOOT` go only to the serial port `ttyS0`, which the
  kernel console does not use and `ci` cannot open; step output goes to the
  virtio console. Marker rule (as in `ci/result-format.md`): the host reads
  markers from the serial port only, accepts `\n` and `\r\n` line endings,
  keys on the first occurrence of each marker, and gives `neutral` for more
  than one `HELIX-CI-INPUT` line or one that does not match its own N, S and
  T.
- **B3.** Pinned runner files, runners executed from pinned blobs or from the
  image, a counting channel the candidate does not author by default, the
  collected-count match, and the restatement above.
- **M3.** Minimal module set, module loading and io_uring disabled before
  steps, user namespaces off except for `suite-a`, and the BPF, perf,
  ptrace, kptr and dmesg restrictions.
- **M4 (format).** Strict typing, no floats, no duplicate keys, exact key
  sets, and an empty step list never passes. The host parser itself is
  increment 2.
- **H7 and H-C (guest side).** Raw-only disk formats and framed input. The
  supervisor writes an in-progress header (`HELIXRUN`) to the result disk
  before anything else, and refuses to run on any boot that finds it or a
  final record, so a reset or panic (`panic=-1` reboots at once instead of
  hanging until a charged timeout) never re-runs the job. Explicit
  `image_type=raw` and ending the job on reset belong to the launcher
  (increment 2).
- **M-C.** `lock_down` is tested offline (order, values, and user
  namespaces only for a literal `true`). Whether the values took effect in a
  booted guest is an increment 2 activation-checklist item: read
  `/proc/sys/kernel/modules_disabled`, `io_uring_disabled` and
  `user/max_user_namespaces` from a probe step. `main()`'s ordering
  (claim the result disk, boot marker, clone, verify, input marker, runner
  pins, stdlib shadows, lock-down, steps) and the stop-on-refusal path are
  tested offline with the system calls stubbed; the real mounts, cgroup and
  sysctl writes are exercised first by the increment 2 activation probe.
- **Symlinks.** A symlink at any component of a pinned, must-be-absent or
  stdlib-shadow-free path refuses the job (`tests -> lib` would otherwise
  hide `lib/json.py` from the tree listing while Python follows it).

## Not verified yet

The image has been built, but never booted. Booting through PVH, the systemd
initrd mounting the erofs store, and the supervisor running end to end are
first exercised in increment 2.

## Open items against the plan

- **Kernel.** The plan asks for a custom `MODULES=n` kernel (`ci/kernel.nix`)
  with virtio built in. This increment keeps the cached stock kernel: in it
  KVM and netfilter are modules, not built in, and the guest carries none of
  them; module loading is disabled before any step. A custom kernel removes
  the remaining built-in surface (for example unprivileged user namespaces
  for `suite-a`). It costs a kernel compile and should be booted, so it
  belongs with the increment 2 launcher.
- **Parity with hosted CI.** Hosted CI runs the parallel
  `scripts/run-suite.sh`; Helix runs the same discovery serially under the
  image's runner. Phase 5 Q1 must show they agree.

## Increment 3: the host platform

`services/helix-ci-platform.nix` (option `helix.ci.platform`, off by default)
decides when CI may run and what is left after it stops. It does not launch
anything: the job template (`helix-ci-job@.service`) and the dispatcher are
separate increments. It attaches to them **by name**, through systemd
drop-ins, so it applies to whatever units they declare:

| Drop-in | Applies to | Sets |
|---|---|---|
| `helix-ci-.service.d/zz-helix-ci-a-platform.conf` | every `helix-ci-*.service`, template instances included (systemd reads dash-prefix drop-in directories) | `Slice=helix-ci.slice`; `Conflicts=` and `Before=sleep.target`; `RequiresMountsFor=` and `ConditionPathIsMountPoint=/var/lib/helix-ci`; `ConditionPathExists=!/run/helix-resources/gaming`; ordered after recovery; `TimeoutStopSec=5` then SIGKILL |
| `helix-ci-job@.service.d/zz-helix-ci-b-job.conf` (and `helix-ci-job-.service.d/`, for per-recipe templates) | every job instance | `ExecCondition=+helix-ci-platform admit --unit %n ...`; `Slice=helix-ci-job.slice` (the per-job memory ceiling); `MemorySwapMax=0` |

The names start `zz-` so they sort after the launcher's own drop-ins, NixOS's
`overrides.conf` included: systemd applies drop-ins in file-name order across
directories, and the last assignment of a setting wins. List settings
(conditions, `Conflicts=`) accumulate, so an earlier reset cannot remove the
platform's. The job file sorts after the platform file (`a-` before `b-`), so
its `Slice=` moves jobs into `helix-ci-job.slice`. The two files have different names on purpose: systemd merges
drop-ins by file name, so a job drop-in with the platform's name would replace
it. A test merges them with a deliberately contradictory launcher unit and
drop-ins, checks the conditions with `systemd-analyze condition --unit`, and
checks with a `Type=oneshot`/`Restart=` probe that a `zz-helix-ci-` file is
applied after the launcher's files.
`tests/test-helix-ci-platform.py` renders both templates
(`services/helix-ci-platform/*.conf`) and runs `systemd-analyze verify` on
throwaway units, so a misspelt directive fails the check instead of being
ignored with a warning, and probes which directories systemd actually reads.

### Owner policy (decision of 2026-12-23)

"One worker initially, 4 cores, 4 GiB, idle priority, external resource
enforcement and unconditional gaming preemption." "Do not introduce a sleep
inhibitor. Recover cleanly after suspension."

| Policy | Where it is enforced |
|---|---|
| One worker | `admit` refuses while another job instance runs, starts or stops. |
| 4 cores, idle priority | `helix-ci.slice`: `AllowedCPUs=4-7,12-15` (four cores and their SMT siblings), `CPUQuota=400%`, `CPUWeight=idle`. The job unit adds its own idle scheduling. |
| 4 GiB, external enforcement | Each job runs in `helix-ci-job.slice`, a child of `helix-ci.slice` with `MemoryMax=4608M` per worker (a 4 GiB guest plus VMM overhead) and `MemorySwapMax=0`. It is a ceiling, not a value: a unit cannot exceed its parent cgroup, and the platform sets no unit `MemoryMax`, so a stricter value from the launcher still applies (the smaller wins). `helix-ci.slice` is the outer ceiling for everything CI runs: `MemoryMax=7G`, `MemorySwapMax=0`, `TasksMax=512`, `ManagedOOMMemoryPressure=kill`. The per-unit ceilings sum to 6.375 GiB (job 4.5 GiB; planned host units broker 128M, dispatch 512M, fetch 1G, report 256M), leaving 0.625 GiB of slack. |
| Unconditional gaming preemption | The arbiter stops `helix-ci.slice` (below), and no CI unit starts while the gaming inhibitor exists. |
| No sleep inhibitor | None exists. Every CI unit conflicts with `sleep.target`, so systemd stops it before sleep: SIGTERM, SIGKILL after 5 s, and up to about 5 s more for the kill to complete, so a stuck unit can delay sleep by up to about 10 s. |
| Clean recovery after suspension | `helix-cistore-resume.service` runs after every resume; `helix-cistore-recover.service` at boot. |

### Admission

`helix-ci-platform admit` runs as root before every job start. Exit 1 skips the
start without failing the unit. It admits only if all of these hold, and any
state it cannot read refuses:

- no gaming inhibitor, and `helix-resources admit` succeeds (arbiter active and
  idle, game lease free);
- `hamcomp-compile.service` is not running. The reverse also holds: with the
  platform enabled, `hamcomp-compile` gains a second `ExecCondition`
  (`compile-gate`) that defers it while a CI job runs;
- `helix-cistore-recover.service` is active: recovery has run this boot. If
  the image was unavailable at boot, jobs stay refused until
  `systemctl start helix-cistore-recover` or the next boot;
- `helix-cistore-resume.service` has not failed (after a failed post-resume
  recovery, jobs stay refused until `systemctl start helix-cistore-resume`
  succeeds);
- the image and every directory above it are owned by root and not group- or
  other-writable, with no symlink, so no user can swap the filesystem root
  later mounts;
- no other job instance is running (one worker);
- `/var/lib/helix-ci` is the expected image: ext4, read-write, on a loop device
  whose backing file is the image (an autofs stub, a tmpfs or another disk
  refuses);
- at least 2 GiB free in the image and 16 GiB on `/`;
- `MemAvailable` at least 12.5 GiB; memory `full avg10` under 1 and CPU `some
  avg10` under 40;
- nix-daemon below its own `MemoryHigh` (above it, nix-daemon is already being
  throttled for memory, so a job would compete with a build).

Ollama needs no lock: its memory is counted in `MemAvailable`, and after a game
the arbiter publishes `idle` only once Ollama is restored, so a job never
starts in the middle of the reload.

Admission is a start condition, not enforcement; the cgroup ceilings are the
enforcement. Admission and `compile-gate` are separate checks, so a compile and
a job that start in the same instant could both pass. Both run under their own
caps (8 GiB and 7 GiB), so that rare overlap is bounded, not unsafe.

### Suspend without an inhibitor (M6)

`Conflicts=sleep.target` stops CI before sleep. The danger is the reverse
direction: `systemctl start` defaults to `--job-mode=replace`, and a start
that conflicts with a queued `sleep.target` start would cancel the suspend.
Jobs are therefore started only with

    helix-ci-platform start INSTANCE     # systemctl start --job-mode=fail --no-block helix-ci-job@INSTANCE.service

A start that lands during a suspend fails, and the suspend proceeds. The
launcher and dispatcher must start jobs through this command (or the same
`--job-mode=fail`). No CI timer may set `WakeSystem`.

### Gaming preemption

`helix-resources daemon` gains a repeatable `--preempt-slice NAME`
(`helix.resources.preemptibleSlices`, which this module sets to
`[ "helix-ci.slice" ]`). See `docs/resource-arbitration.md`.

### Scratch storage (M7)

A fixed 16 GiB ext4 image, `/mnt/helix_ssd_a/.helix-ci-scratch.img`,
loop-mounted at `/var/lib/helix-ci` (`nosuid,nodev,noexec`).

- **Why helix_ssd_a.** It is a SATA SSD separate from the root NVMe (system,
  nix-daemon, desktop) and from `games_nvme`. Helix's I/O scheduler is `none`,
  so I/O weights are not enforced; a separate device is the only isolation
  that works. On 2026-12-23 it had about 129 GiB free. The root NVMe had about
  72 GiB free and holds the Nix store, so a permanent 16 GiB allocation there
  costs the system headroom it needs for builds and generations. `games_nvme`
  is the gaming disk.
- **hamComp's headroom.** hamComp's storage check defers its compile when the
  host volume of its workspace image (also helix_ssd_a) has less free space
  than max(10%, 50 GiB): about 92 GiB here. `helix-cistore-image.service`
  creates the image only if, afterwards, that reserve plus a 2 GiB margin still
  holds (plus hamComp's initial image size, if its image does not exist yet),
  using the same formula. It runs after hamComp's own image creation. On
  2026-12-23 that leaves about 21 GiB above hamComp's reserve, down from 37.
  The image is allocated up front (not sparse), created once, and never grown,
  reformatted or deleted unattended. Creation refuses unless every directory
  down to the image's is root-owned and not group- or other-writable (no
  symlinks), and formats the new file through its open descriptor
  (`/proc/self/fd/N`), never by a path that could be swapped. It runs with
  `PrivateDevices=yes`: the loop device is set up later by the mount unit, so
  it needs no device node.
- **Fail closed, never onto root.** The mount is not in fstab, is not `nofail`
  and has no automount (an autofs stub would satisfy
  `ConditionPathIsMountPoint` with the image absent). It is mounted only as a
  dependency of a CI unit or recovery. Every CI unit has
  `RequiresMountsFor=/var/lib/helix-ci` and `ConditionPathIsMountPoint`, and
  admission checks the mount's backing file. If the SSD or image is missing,
  nothing CI runs; boot is unaffected. No tmpfiles rule creates anything under
  the mount point, because on an unmounted image it would land on the root
  disk; recovery creates the layout after verifying the mount.

Layout (created by recovery, root-owned): `scratch/<instance>/` per job (the
launcher's working directory; the instance name is the systemd instance),
`results/` (records, rotated: older than 30 days, then oldest first above
4 GiB) and `recovery/cancelled.jsonl` (one line per cancelled job, one rotated
generation at 1 MiB).

### Recovery

`helix-cistore-recover.service` (at boot, kept active; admission requires it)
and `helix-cistore-resume.service` (after every resume) run
`helix-ci-platform recover`. They are named outside the `helix-ci-` prefix,
so they run even when no CI unit may. Recovery:

1. refuses unless `/var/lib/helix-ci` is the expected image;
2. if any `helix-ci-*` service is running, or a job instance has a queued
   start (its launcher has prepared its scratch), leaves scratch alone: its
   owner is alive and will collect it. A CI service merely queued behind
   recovery at boot has not run and owns nothing;
3. otherwise records every scratch entry as `cancelled` (cause `boot` or
   `resume`) and removes it, then clears failed job units (`reset-failed`), so
   a job SIGKILLed at a stop leaves no residue;
4. rotates `results/`.

It never reads a file a job wrote: it lists names, reads metadata and unlinks,
through directory descriptors that never follow a symlink. Recovery and image
creation run at idle CPU priority (`SCHED_IDLE`, nice 19) with the idle I/O
class, which Helix's `none` scheduler does not enforce, and without device
nodes.

### Composition with the launcher

The launcher increment defines `helix-ci-job@.service`, and the dispatcher
increment defines its own `helix-ci-*` units. They get the platform drop-ins
automatically. What they must do in return:

- start jobs only through `helix-ci-platform start` (`--job-mode=fail`);
- keep each job's working files in `/var/lib/helix-ci/scratch/<instance>/`;
- not redefine `helix-ci.slice` with different values (it is defined here);
- treat a job stopped by the arbiter, by sleep or by recovery as `cancelled`,
  and requeue it.

### Owner acceptance on Helix (not verifiable offline)

Each needs the platform and the launcher enabled and activated.

- **Game during a job.** Start a game through `helix-game` while a job runs.
  The job stops within about 2 s (`journalctl -u helix-resource-arbiter`, and
  `systemctl status helix-ci.slice`), `helix-resources status` reaches
  `gaming` without waiting for it, and no `helix-ci-*` unit starts until the
  game exits.
- **Suspend during a job.** `systemctl suspend` while a job runs. The job stops
  before sleep (journal: stopped by `sleep.target`), the machine suspends
  promptly, and after resume `helix-cistore-resume` records the job as
  `cancelled` and scratch is empty.
- **Start during a suspend.** Run `helix-ci-platform start probe` immediately
  after `systemctl suspend`. The start fails and the suspend proceeds.
- **Reboot mid-job.** After the reboot, `helix-cistore-recover` records the job
  as `cancelled` and scratch is empty.
- **Storage absent.** With the image's SSD unavailable (or the image renamed),
  no CI unit starts and nothing appears under `/var/lib/helix-ci` on the root
  disk.
