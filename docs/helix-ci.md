# Helix CI (Operation Captive Power)

Helix CI is planned to run routine CI for two of the owner's private
repositories in disposable Cloud Hypervisor microVMs on Helix, side by side
with hosted Actions. Every
VM has no network device, a read-only Nix-built root and a RAM-backed work
area. This page covers **increment 0**, host hardening, which is part of the
system configuration; **increment 1**, the guest image and the recipe
registry (**build only**); **increment 2**, the jailed one-shot launcher
(`services/helix-ci.nix`); and **increment 3**, the host platform
(`services/helix-ci-platform.nix`). Both units are imported but **disabled by
default** (`helix.ci.enable` and `helix.ci.platform.enable`): nothing is
installed or booted until the owner enables them, and every increment 2 run
is an explicit owner command. Nothing talks to GitHub yet.

The design and the independent security review are kept outside this
repository. Increment 1 folds in the review findings listed below.

## Host hardening (increment 0)

`system/virtualisation.nix` narrows the host's virtualisation surface before
any CI guest exists (owner decision D2; review findings B1 and M2):

- **`kvm_amd nested=0`.** With nested SVM on, a guest that reaches its own
  ring 0 can set `EFER.SVME` and run `VMRUN`, which the host kernel then
  emulates; that code has had guest-to-host escapes. Nothing on Helix uses
  nested virtualisation. The option is read when `kvm_amd` loads, so it takes
  effect after a reboot.
- **`/dev/kvm`, `/dev/vhost-net` and `/dev/vhost-vsock` are 0660 `root:kvm`.**
  The NixOS systemd build makes them 0666, so every local uid could create VMs
  and vhost workers. A `99-local.rules` rule overrides the mode.
- **The node modes are set in both places that set them.**
  - A `99-local.rules` udev rule sorts after systemd's default rule, and the
    later `MODE=` wins.
  - systemd's tmpfiles `static-nodes-permissions.conf` sets 0666 with `z`
    lines. `z` is an adjust item: every file's lines run, in file order, so
    an earlier 0660 line would simply be overwritten. The file is therefore
    shadowed by name (`environment.etc."tmpfiles.d/static-nodes-permissions.conf"`).
    The replacement is upstream's text with only the three lines changed,
    and the build fails if upstream stops carrying them as expected.
- **Ordinary virtualisation is kept.** An audit before the change found no
  process, unit, package or project using the devices.
  - The owner joins `kvm`, for local VMs. This does not restrict code that
    runs as the owner.
  - Nix builds with the daemon's `kvm` system feature (nixos-test VM tests)
    run in a user namespace that drops supplementary groups (`setgroups` is
    `deny`). A probe build on Helix showed this. Group membership therefore
    cannot reach them, and QEMU would silently fall back to TCG. The sandbox
    keeps the build user's primary group, `nixbld`, so `/dev/kvm` carries the
    POSIX ACL entry `group:nixbld:rw`. udev sets it, and a tmpfiles `a+` line
    restores it.
  - Helix CI job units get `kvm` through `SupplementaryGroups=kvm`.
  - Every other uid loses access.
- `tests/invariants/virtualisation.nix` pins:
  - the module option, and that `kvm_amd` stays out of the initrd;
  - the three udev rules and the ACL, with no other local rule that could
    loosen the nodes;
  - the tmpfiles lines;
  - that the owner is the only `kvm` member.
- `tests/kvm-device-policy.nix` (`check.sh --full`) checks the generated
  configuration, every package and every `environment.etc."tmpfiles.d/*"`
  file included:
  - it replays the udev rules;
  - it runs the **real** `systemd-tmpfiles --root=<scratch> --create` over
    every line that can touch the three nodes, with owners stripped and the
    nodes starting at 0666.

  It requires an effective 0660 `root:kvm` and the ACL. It runs in `--full`,
  not the quick check, because it needs the built udev rules and every
  tmpfiles package of the system (a large substitution on a fresh machine).

After activation and a reboot, check:

```bash
./scripts/kvm-access-check.sh   # after a fresh login; no sudo
```

It checks that `nested` is 0, that the three nodes are `660 root:kvm`, and
that the session holds `kvm`. It then builds `tests/kvm-access-probe.nix`: a
sandboxed build that needs the `kvm` feature and must open `/dev/kvm`
read-write, as a nixos-test VM does. The probe runs only once `/dev/kvm` is
`660 root:kvm`; on a world-writable node it would pass for the wrong reason.

## Files

| File | Purpose |
|---|---|
| `system/virtualisation.nix` | Host hardening: no nested SVM, KVM and vhost devices 0660 `root:kvm` (increment 0). |
| `tests/invariants/virtualisation.nix` | Host hardening invariants. |
| `tests/check-kvm-device-policy.py`, `tests/kvm-device-policy.nix` | Replay of the built udev and tmpfiles rules (`check.sh --full`). |
| `scripts/kvm-access-check.sh`, `tests/kvm-access-probe.nix` | Post-deployment check, including a sandboxed kvm-feature build that must open `/dev/kvm`. |
| `ci/guest.nix` | NixOS guest module: no networking, no logins, no setuid wrappers, user `ci`, the supervisor unit. |
| `ci/image.nix` | Builds the guest. `nix-build ci/image.nix` gives `vmlinux`, `initrd`, `root.erofs`, `cmdline`, `recipes.json`, `ci-uid` and `audit.txt`. |
| `ci/recipes.nix` | The recipe registry: `suite-a` and `unit-b`, each bound to a repository by numeric id. |
| `ci/supervisor.py` | Guest-side supervisor (root): input verification, runner pins, lock-down, steps as `ci`, the result record. |
| `ci/test-runner.py` | Trusted unittest runner baked into the image (collect and run modes, counts on a pipe). |
| `ci/audit.py` | Closure audit run as a build dependency of the image. |
| `ci/result-format.md` | Kernel command line, input disk, result disk and record formats. |
| `tests/invariants/helix-ci-image.nix` | Evaluation-time invariants (registered in `tests/system-invariants.nix`). |
| `tests/test-helix-ci-supervisor.py` | Offline supervisor and runner fixtures (run by `check.sh`). |
| `services/helix-ci.nix` | Increment 2: `helix.ci.enable` (default off), the job, probe and guest-probe templates, the fetch and dispatch units, `helix-ci.slice`, the polkit rule and the commands. |
| `ci/probe-guest.nix`, `ci/svm-probe.py` | The guest-root probe image variant (`nix-build ci/image.nix --argstr variant probe`): SVM, lock-down and device checks, then a deliberate reset. Never receives candidate input. |
| `scripts/helix-ci-vmm.sh` | The job units' `ExecStart`: Cloud Hypervisor with raw disks, no network, a reset ending the VMM; or the posture probe when `HELIX_CI_PROBE=1`. |
| `scripts/helix-ci-pack.py` | Unprivileged, bounded input builder for `helix-ci-run --tree`. |
| `scripts/helix-ci-submit.py` | The only root step: copies bytes from standard input into the spool and starts fetch and dispatch. |
| `scripts/helix-ci-fetch.py` | Verifies a submitted input as `helix-ci-fetch` and writes the canonical input and host facts. |
| `scripts/helix-ci-dispatch.py` | Launches, watches and decides as `helix-ci`; owns every job file. |
| `scripts/helix-ci-verdict.py` | The strict host verdict and result parser (pure). |
| `scripts/helix-ci-posture-probe.py` | The posture probe run inside the real job template. |
| `scripts/helix-ci-run.sh`, `scripts/helix-ci-activation-check.sh` | The owner's commands. |
| `tests/invariants/helix-ci.nix`, `tests/helix-ci-units.nix`, `scripts/checks/helix-ci.sh` | Unit invariants with the platform enabled too; `systemd-analyze verify` of every generated unit with the platform drop-ins applied (quick `check.sh`, evaluation only). |
| `tests/test-helix-ci-verdict.py`, `tests/test-helix-ci-dispatch-local.py` | Parser corpus, pack, fetch and dispatcher fixtures (run by `check.sh`). |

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

Every step runs as uid `ci` with `HOME=/home/ci`, a bind of `/work/home`, so it
stays under the work tmpfs's size cap. It is outside `/work` because a test
whose own sandbox mounts its workspace at `/work` (hamLife's verify sandbox)
would otherwise see `$HOME`'s parent. Before `lock_down`, the supervisor also
links each executable on the recipe's `PATH` into `/usr/bin` as root: PATH
order wins, the guest's own entries are kept, and only `/nix/store` targets are
linked. Code that looks tools up in `/usr/bin` rather than on `PATH` finds the
recipe's toolchain there, as on a hosted runner. Only `/usr/bin` is filled:
`/run/current-system/sw/bin` holds the guest's minimal system packages and
`/bin` only `sh`. Both came from
activation check 4 (2026-12-23).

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

## Increment 2: the jailed launcher

### How a local run works

`helix-ci-run --tree DIR --recipe NAME [--rev REV]` runs one recipe on one
commit of a local repository. It is the only way to start a job in this
increment (the GitHub path is increment 4).

The launcher runs on the increment 3 platform, and `helix.ci.enable` requires
`helix.ci.platform.enable`. The platform's drop-ins own the following for every
`helix-ci-*` unit:
- the slices (`helix-ci.slice`; jobs in `helix-ci-job.slice`);
- root admission;
- the gaming, sleep and storage conditions;
- the 5 s stop.

Every per-job file lives on the platform's loop-mounted image, under
`/var/lib/helix-ci/scratch/<id>/`:

| Path | Owner and mode | Contents |
|---|---|---|
| `scratch/<id>/` | `helix-ci`, 0750 | created by `helix-ci-submit` after it checks the mount |
| `scratch/<id>/spool/` | `helix-ci-fetch:helix-ci`, setgid 2750 | request, submitted bytes, verified input, facts |
| `scratch/<id>/job/` | `helix-ci`, 0700 | the dispatcher's five job files |
| `scratch/<id>/record.json` | `helix-ci` | the dispatcher's record |

`helix-ci-submit` copies the record to `results/<id>.json` and removes
`scratch/<id>`. The platform's recovery removes anything still in `scratch/`
after a reboot or resume, and rotates `results/`. No tmpfiles line touches
`/var/lib/helix-ci`, so nothing races the mount, and the platform's recovery
needed no change.

1. **Pack, as the owner, bounded.** `helix-ci-pack` runs in a transient user
   scope (`MemoryMax=1G`, no swap, `RuntimeMaxSec=120`) with `RLIMIT_FSIZE`.
   It clones the source with `--no-local --bare`, so git only runs
   upload-pack against it (the path git serves to untrusted clients: the
   source's hooks, fsmonitor, filters, diff drivers and aliases never run),
   with no system or global configuration and replace objects off. T is the
   tree line of the raw commit object. Blob sizes, entry counts and gitlinks
   are checked from the tree listing before anything is written. Nothing is
   checked out. The output is the framed bundle of `ci/result-format.md`.
2. **Submit, as root, bytes only.** `sudo helix-ci-submit job` refuses unless
   the scratch image is mounted. It reads the framed input from standard
   input (the caller's permissions decide what can be read), writes it into
   `scratch/<id>/spool` and starts the next two units with `--job-mode=fail`. Root never runs git and never reads a
   job-written file (review B2, H6).
3. **Fetch, as `helix-ci-fetch`, bounded.** 1G, 300 s, `LimitFSIZE=1G`, no
   network. The bundle is fetched into a fresh bare repository with fsck,
   under a private ref namespace (a bundled `refs/replace/*` is never
   honoured). The commit must be present with its full history. W, the
   recipe's pinned runner blobs and its must-be-absent paths (including
   through a symlinked directory) are read from the object database. Any
   mismatch is `action_required` and no VM starts. Otherwise it writes a
   canonical bundle of S's history alone and its SHA-256.
4. **Dispatch, as `helix-ci`, bounded.** 512M, no network. It does the
   following:
   - creates the job directory (0700) and the five job files itself, and
     holds descriptors to them;
   - copies and hashes the input, and hashes it again just before launch (H1);
   - just before the start, re-opens each path with `O_PATH|O_NOFOLLOW` and
     requires the inode it holds (H6);
   - compares the instance's `systemctl show` output with the values Nix
     generated, including the system-call filter, namespaces, binds, hidden
     paths and `ExecStart`, and refuses with `neutral` on any difference (M5);
   - starts the job through `helix-ci-platform start` (`--job-mode=fail`;
     M6) and watches it: a second
   boot marker stops the VMM (H7), a game starting stops it (`cancelled`),
   and a timeout below the recipe's CPU floor is `neutral` (M8). It then
   reads the serial port, console and result disk through its own
   descriptors and calls the verdict. The record goes to
   `scratch/<id>/record.json` (then `results/<id>.json`), with log text
   stripped of escape and control bytes (M12). Repositories are identified by numeric id
   (`repoId`), never by name.

### The job unit

One template per recipe, `helix-ci-job-<recipe>@<id>`, so `RuntimeMaxSec` is a
real unit property: the recipe's `timeoutSec` plus 300 s for boot and the input
clone. All job, probe and guest-probe templates come from one Nix function
(`ciSandbox`):

| Group | Settings |
|---|---|
| Identity | a fresh `DynamicUser`, `SupplementaryGroups=kvm` |
| Devices | `PrivateDevices`, `DevicePolicy=closed`, `DeviceAllow=/dev/kvm rw`, `/dev/kvm` bound in |
| Filesystem | a confinement chroot with only the launcher's closure (Cloud Hypervisor, the image, the probe) and five job files bound singly: `args`, `input.raw` (read-only), `result.raw`, `serial.log`, `console.log`; `ProtectSystem=strict`, `ProtectHome`, `InaccessiblePaths` for `/mnt`, `/media`, `/run/user`, `/home` and the CI state directories; `PrivateTmp=disconnected` (a private tmpfs charged to the unit, never the root disk), `PrivateIPC` |
| Network | `PrivateNetwork`, `IPAddressDeny=any`, `RestrictAddressFamilies=AF_UNIX` |
| Kernel and `/proc` | `ProtectProc=invisible`, `ProcSubset=pid`, `ProtectKernel{Tunables,Modules,Logs}`, `ProtectControlGroups`, `ProtectClock`, `ProtectHostname` |
| Privilege | empty `CapabilityBoundingSet`, `NoNewPrivileges`, `RestrictNamespaces`, `RestrictSUIDSGID`, `LockPersonality`, `SystemCallFilter=@system-service` |
| Resources | `MemoryMax=4608M` (inside the platform's 4608M `helix-ci-job.slice`), `MemorySwapMax=0`, `CPUQuota=400%`, `AllowedCPUs=4-7,12-15`, `CPUWeight=idle`, `CPUSchedulingPolicy=idle`, `Nice=19`, `IOSchedulingClass=idle`, `TasksMax=64`, `OOMPolicy=continue`, `RuntimeMaxSec`, `TimeoutStopSec=5`, `LimitCORE=0`, `LimitFSIZE=64M` |
| Logs | `LogRateLimitIntervalSec`, `LogRateLimitBurst`, `LogLevelMax=notice` |
| Gating (platform drop-ins) | `Slice=helix-ci-job.slice`, the platform's root admission, the gaming and storage conditions, `Conflicts=` and `Before=sleep.target` |

The following settings are deliberate:
- **`PrivateUsers=false`.** `DynamicUser` already gives a fresh uid with no
  capabilities. A private user namespace would add nothing to that, and would
  leave the `kvm` group unmapped inside it, which is the one access the unit
  must keep.
- **`OOMPolicy=continue`.** The VMM is one process, so an OOM kill ends it
  either way. The posture probe must survive its own containment test to
  report it; systemd's default, `stop`, would end the probe first.

The VMM runs with `--seccomp true`, 4 vCPUs with `nested=off`, 4 GiB, and
three disks, each `image_type=raw,backing_files=off`. Markers go to the serial
port and step output to the console, each written to a dispatcher-created
file. `--guest-reset-action exit-vmm` makes a guest reset end the VMM instead
of re-opening the disks. There is no `--net`, `--vsock`, `--fs`, `--pmem` or
`--api-socket` (H7, L6). The invariants pin all of this.

`helix-ci-job-probe-<recipe>@` is the same template with `HELIX_CI_PROBE=1`,
which runs the posture probe instead of the VMM (M13). The guest-root probe is
`helix-ci-job-guestprobe@`. Both names start with `helix-ci-job-`, so the
platform's job drop-in (`helix-ci-job-.service.d`) gives them the job's slice,
admission and conditions, and `helix-ci-platform start` accepts them. The invariant requires the two
to be identical apart from that variable. At run time, the dispatcher compares
their `systemctl show` output, with only identity and state keys excluded.

### Activation checklist

The owner activates only when every item holds. Run it with:

```bash
helix-ci-activation-check --benign unit-b=/path/to/clean/checkout --benign suite-a=/path/to/clean/checkout
```

It prints `PASS` or `FAIL` for each item and exits non-zero on any failure.
Without `--benign`, it ends `INCOMPLETE` (exit 3), never `PASS`: item 6 is
required.

1. **Increment 0 is active:** `nested=0`, and the three devices are `660 root:kvm`.
2. **Guest-root probe** (`helix-ci-job-guestprobe@`, the probe image).
   It must show all of the following:
   - CPUID `0x80000001` ECX bit 2 is clear;
   - setting `EFER.SVME` raises `#GP` (`EIO` from the msr driver);
   - after the supervisor's own `lock_down`, `modules_disabled=1`,
     `io_uring_disabled=2` and user namespaces are off (M-C);
   - `lo` is the only interface;
   - the disks are exactly `vda`, `vdb` and `vdc`;
   - there is no kvm, vsock or dri device.
3. **Cloud Hypervisor 55 behaves as assumed.** It must show all of the
   following:
   - it accepts `image_type=`, `backing_files=`, `--guest-reset-action` and
     `nested=`;
   - the serial port carries the markers and the console carries guest
     output;
   - after the probe writes a qcow2 header with a backing file to `vdc` and
     resets the guest, the VMM exits cleanly (exit 0, `Result=success`)
     without a second boot, and the host finds those bytes verbatim in a
     64 MiB regular file.

   If any of these fails, switch to Firecracker before activation (H7).
4. **The posture probe, in each recipe's real template, is denied:**
   - home, the NAS and game mounts, `/run/user` and the 1Password socket;
   - `/etc/helix-ci`, `/etc/nixos/secrets`, all of `/var/lib` (the factory
     ledger included) and the CI state directories;
   - D-Bus, journald, userdb and nscd;
   - `/run/helix-resources/lease`;
   - GPU, vhost and vsock devices;
   - TCP to the LAN resolver and to Ollama;
   - any other process in `/proc`.

   It must also show all of the following:
   - `/dev/kvm` and its own job files work;
   - it holds no capabilities, has `NoNewPrivs` and a seccomp filter, and runs
     with a DynamicUser uid in the `kvm` group;
   - the probe and job instances' `systemctl show` output is equal;
   - the **kernel's** limits on its own cgroup, read inside the running unit,
     are the declared ones: `memory.max` 4608M, `memory.swap.max` 0,
     `pids.max` 64, `cpu.max` `400000 100000` and `cpuset.cpus.effective`
     `4-7,12-15`;
   - it sits in `helix-ci-job.slice` and runs under `SCHED_IDLE`;
   - a child that allocates past the ceiling is OOM-killed inside the unit;
   - threads beyond `pids.max` cannot start.
5. **Effective limits.** Each job template reports exactly the generated
   values (`match`). A `MemoryMax=8G` runtime drop-in on one instance must
   give `conclusion: neutral` naming `MemoryMax`; the check removes the
   drop-in afterwards (M5).
6. **First benign runs** (`--benign`, required). Each recipe gives `success`
   on a clean checkout. The record holds boot, input, total time and
   `memory.peak`.

### Not verified yet (needs the owner on Helix)

Nothing in increment 2 has booted a VM, started a unit or changed the running
system. Evaluation, unit generation, `systemd-analyze verify`, both image builds
and the offline fixtures pass. The activation checklist is the first real run
of each of these:
- the confinement chroot with `PrivateDevices` and a bound `/dev/kvm`;
- `SystemCallFilter=@system-service` under Cloud Hypervisor;
- the polkit rule;
- the exact `systemctl show` renderings (for example `IPAddressDeny` and
  `DeviceAllow`).

A failure there is safe: the dispatcher refuses (`neutral`), and nothing runs.

### Deviations from the plan, and why

- **Input format.** Increment 1 fixed the input as a framed git bundle with
  full history, not a single-commit pack, because the supervisor refuses
  shallow input. The host writes it from a fresh temporary repository, never
  a persistent mirror.
- **Serial and console are files, not a socket.** The dispatcher creates both
  files and binds them in, exactly like `result.raw` (H6). This also avoids
  losing early markers before a socket client connects. `LimitFSIZE=64M`
  bounds them, and the dispatcher keeps the first and last MiB.
- **Reset handling** uses Cloud Hypervisor's own `--guest-reset-action
  exit-vmm`. A second boot marker still gives `neutral`. Per-VM `nested=off`
  backs up the host's `nested=0`.
- **Fetch and dispatch are oneshot units,** so their run is bounded by
  `TimeoutStartSec=`. `systemd-analyze verify` showed that systemd ignores
  `RuntimeMaxSec=` on a oneshot.
- **Gaming preemption** is the platform's: the arbiter stops `helix-ci.slice`
  the moment gaming starts. The dispatcher also marks a job it sees stopped
  that way as `cancelled`.
- **Storage** is the platform's fixed-size image. With no image there is no
  run, and nothing falls back to the root disk (M7).
- **The floor** is the recipe's `minTests`. There is no trusted
  default-branch baseline yet, and there is no deletion credit (M11).

### Review findings increment 2 addresses

| Finding | Where |
|---|---|
| B1 | `nested=off` per VM. The guest-root probe (CPUID plus `EFER.SVME`) is activation item 2. Increment 0 sets `nested=0`. |
| B2 (host side) | The unprivileged bounded pack builder. Root copies bytes only. Fetch verifies in a fresh repository without checkout. |
| H1 (host side) | Explicit ref namespace and replace objects off. T is read from the raw commit. The input is hashed at record and at launch. The verdict requires the nonce-bound `HELIX-CI-INPUT` line. |
| H2 | Ceilings on the pack scope, fetch, dispatch and every job unit; git limits; size and entry prechecks. |
| H6 | Dispatcher-created files, bound singly, read through held descriptors with `O_NOFOLLOW` and `fstat` checks. No root reads job files. |
| H7 | Raw image types, backing files off, reset exits the VMM, a second boot gives `neutral`, and the qcow2-header reset is activation item 3. |
| M1 | The allowlist chroot, the `Protect*` set, `ProtectProc`, the system-call filter and `IPAddressDeny=any`, verified by the posture probe. |
| M4 | `scripts/helix-ci-verdict.py`, tested against the guest's own encoder. |
| M5 | One template per recipe, the run-time `systemctl show` comparison, the mis-set drop-in check (activation item 5), and `systemd-analyze verify`. |
| M8 | The CPU floor at timeout. |
| M12, L4 | Stripped log text and journal rate limits. |
| M13 | The probe sibling of the real template, with an invariant and a run-time comparison. |
| L6 | An invariant forbids `--api-socket`, `--net`, `--vsock` and other device flags. |

## Not verified yet (increment 1)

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
| `helix-ci-job@.service.d/zz-helix-ci-b-job.conf` (and `helix-ci-job-.service.d/`, for per-recipe templates) | every job instance | `Requires=` and `After=helix-ci-admit@%p:%i.service` (admission, below); `Slice=helix-ci-job.slice` (the per-job memory ceiling); `MemorySwapMax=0` |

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
| One worker | `admit` refuses while another job instance runs, starts or stops, or holds an admission (its `helix-ci-admit@` unit admitting or admitted). |
| 4 cores, idle priority | `helix-ci.slice`: `AllowedCPUs=4-7,12-15` (four cores and their SMT siblings), `CPUQuota=400%`, `CPUWeight=idle`. The job unit adds its own idle scheduling. |
| 4 GiB, external enforcement | Each job runs in `helix-ci-job.slice`, a child of `helix-ci.slice` with `MemoryMax=4608M` per worker (a 4 GiB guest plus VMM overhead) and `MemorySwapMax=0`. It is a ceiling, not a value: a unit cannot exceed its parent cgroup, and the platform sets no unit `MemoryMax`, so a stricter value from the launcher still applies (the smaller wins). `helix-ci.slice` is the outer ceiling for everything CI runs: `MemoryMax=7G`, `MemorySwapMax=0`, `TasksMax=512`, `ManagedOOMMemoryPressure=kill`. The per-unit ceilings sum to 6.375 GiB (job 4.5 GiB; planned host units broker 128M, dispatch 512M, fetch 1G, report 256M), leaving 0.625 GiB of slack. |
| Unconditional gaming preemption | The arbiter stops `helix-ci.slice` (below), and no CI unit starts while the gaming inhibitor exists. |
| No sleep inhibitor | None exists. Every CI unit conflicts with `sleep.target`, so systemd stops it before sleep: SIGTERM, SIGKILL after 5 s, and up to about 5 s more for the kill to complete, so a stuck unit can delay sleep by up to about 10 s. |
| Clean recovery after suspension | `helix-cistore-resume.service` runs after every resume; `helix-cistore-recover.service` at boot. |

### Admission

`helix-ci-platform admit` runs as root before every job start, in its own unit,
`helix-ci-admit@<job prefix>:<instance>.service`: a oneshot that every job unit
`Requires=` and is ordered after. There is one per job unit, so two templates
on one instance never share an admission. A refusal (exit 1) fails the admit unit, so the job's
start fails on its dependency and the job unit never activates; the reason is
in `journalctl -u 'helix-ci-admit@<job prefix>:<instance>'`, and the dispatcher
reports it at once. Admitted, the unit stays active (`RemainAfterExit=`) and holds the
instance's worker slot until the job no longer needs it (`StopWhenUnneeded=`).
The admit unit is a `helix-ci-` unit, so the platform drop-in (slice, the
scratch mount dependency, sleep) applies to it, but its own drop-in
(`helix-ci-admit@.service.d/zz-helix-ci-c-admit.conf`) clears the platform's
conditions: systemd counts a skipped `Requires=` dependency as started, so a
condition miss on the admit unit would let the job through unadmitted.
Admission checks gaming and storage itself and refuses. It is not a
`helix-ci-job` unit, so the job drop-in does not apply. It runs as root with no capabilities, no network and no
confinement chroot.

Admission is deliberately **not** an `ExecCondition=` of the job unit. On
systemd 262 even a `+` (full-privilege) `ExecCondition=` is spawned inside the
unit's mount namespace and confinement chroot, which holds only the VMM's
closure; the helper is not there, and systemd treats the spawn failure as a
condition miss: the start is skipped with `Result=success`, and the job's
`LogLevelMax=notice` hides the reason. That silently refused every job at
activation on 2026-12-23. An invariant (`tests/invariants/helix-ci.nix`) now
forbids `ExecCondition=` on any confined CI unit or job drop-in, and the
dispatcher's M5 check verifies each job's `Requires=`/`After=` on its admit
unit before every start.

Pressure is waited out, not refused at once. The pressure thresholds (memory
`full` avg10 under 1, CPU `some` avg10 under 40) are 10-second averages, and a
job's VM leaves a spike behind it: on 2026-12-23 every job started straight
after another was refused for memory pressure while the host was otherwise
idle. Admission runs with `--settle-sec 40`: on a pressure refusal it re-runs
the whole check every 2 s for up to 40 s (inside the admit unit's 75 s
`TimeoutStartSec=`), logging "admission waiting" once; every other refusal
(gaming, the arbiter, worker limit, storage, `MemAvailable`, nix-daemon above
its `MemoryHigh`) is immediate, and one appearing during the wait ends it. The
dispatcher keeps following a job whose admit unit is still activating, for at
most 105 s.

It admits only if all of these hold, and any state it cannot read refuses:

- no gaming inhibitor, and `helix-resources admit` succeeds (arbiter active and
  idle, game lease free);
- `hamcomp-compile.service` is not running. The reverse also holds: with the
  platform enabled, `hamcomp-compile` gains a second `ExecCondition`
  (`compile-gate`) that defers it while a CI job runs or holds an admission;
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

## Increment 4: GitHub in shadow mode

`helix.ci.shadow.enable` (services/helix-ci-shadow.nix) defaults to false.
Enabling it is the owner's activation. In shadow mode Helix CI reads enrolled
repositories' heads from GitHub and records verdicts locally. **Nothing is
ever written to GitHub**: no token the broker can mint has a write
permission, and there is no reporter.

### How a shadow run works

1. **`helix-ci-poll`** (timer, every minute; user `helix-ci-poll`; public
   IPv4 only).
   - For each recipe's repository, by numeric id, it reads the repository,
     its default-branch head and its open pull requests, with ETags.
   - A head is queued (`/var/lib/helix-ci/github/queue/<recipe>-<sha>.json`)
     only when, on this tick:
     - the repository is the enrolled id and private;
     - for a pull request, `head.repo.id == base.repo.id ==` the enrolled id
       (no forks), the base is the default branch, and the author's numeric
       id is on `helix.ci.shadow.authorIds`.
   - A change of id, name, visibility or default branch is logged as `ALERT`
     (H8).
   - A head already done (`/var/lib/helix-ci/shadow/done/<recipe>-<sha>`) is
     never queued again. The queue is capped at 200 entries.
2. **`helix-ci-shadow`** (timer, every minute; root; no network; four
   capabilities: `CAP_CHOWN`, `CAP_FOWNER`, `CAP_FSETID`, `CAP_DAC_OVERRIDE`).
   - It re-validates every queue entry as untrusted: a small regular file
     with one link, whose name, recipe, repository id and commit agree, for
     a recipe enrolled for that id. It removes anything else.
   - It runs the oldest entry through `helix-ci-submit job --github`.
   - It appends one line to `shadow/index.jsonl` and marks the head done.
     A neutral result (admission refused, a failed download) is retried up
     to six times, with growing spacing.
3. **`helix-ci-submit --github`** starts **`helix-ci-github-fetch@<id>`**
   (user `helix-ci-github`; public IPv4 only).
   - The unit sees only its own `request.json` (read-only) and
     `spool/download/`, through `TemporaryFileSystem=` and binds.
   - It fetches the one commit with its full history into a fresh bare
     repository: explicit refspec, the hardened git configuration of
     `helix-ci-pack.py`, no tags or submodules.
   - It writes the same framed bundle that a local pack makes.
   - Root then copies at most the input bound of those bytes, opened
     without following links, into `spool/submitted.raw`.
4. From there the run is a local run (above). The **no-network verifier**
   (`helix-ci-fetch@`) treats the bytes as hostile, then the dispatcher
   launches the jailed VM. The record says `"source": "github"`.

### Tokens (H5)

- **The broker holds the key.** `helix-token-broker`, socket-activated on
  `/run/helix-token-broker.sock` (root:`helix-ci-peers` 0660), is the only unit
  with `LoadCredential=`. It loads `/etc/helix-ci/app-key.pem`.
- **Peers are known by uid.** A peer is identified by `SO_PEERCRED` alone.
  The request is the single word `token` and carries no permission or
  repository field.
- **Each peer has fixed permissions:**
  - `helix-ci-poll`: `contents:read` (the branch-head endpoint needs it),
    `metadata:read` and `pull_requests:read`;
  - `helix-ci-github`: the same three, so the download can re-check a
    head's eligibility itself.
- **Tokens are restricted.** A token covers the enrolled repository ids only.
  The broker refuses a grant wider than requested, or one covering other
  repositories.
- **Tokens are short-lived.** A token is cached per peer until five minutes
  before it expires (an hour at most).
- **The JWT** is RS256, signed by `openssl dgst -sign` reading the credential
  file. The key never reaches argv, the environment or the journal.
- **Git gets the token from a pipe.** It reaches git through a credential
  helper that reads an inherited pipe descriptor. It is never in argv, the
  environment, a config file or a URL, and it is scrubbed from any error text.

### Network

The three network units reach public IPv4 only:
- **Denied:** loopback, link-local, multicast, every private, shared, test and
  reserved range, and all of IPv6. GitHub has no IPv6.
- **Name resolution** goes through nscd's Unix socket, so **no resolver
  address is allowed**. Without nscd, glibc's own DNS queries are denied and
  the units fail closed.
- **Other units have no network at all:** the root shadow unit, the directory
  unit, the verifier, the dispatcher and the VM.

### Hardening after the security review of #265

- **B1: the poller can't redirect root.** `github/` is root's. The poller owns
  only `queue/` and `state/`, which `helix-ci-github-dirs` (root, no network)
  makes and which it cannot rename or replace with a link. The shadow
  service opens the queue `O_DIRECTORY|O_NOFOLLOW` and lists, opens and
  unlinks only through that descriptor. Hardlinked entries are refused.
- **B2: the spool keeps its setgid bit.** The shadow unit has `CAP_FSETID`,
  so the bit survives when root, outside group `helix-ci`, sets it.
- **B3: the poller can read the branch head.** The poller has `contents:read`,
  which GitHub requires for the branch-head endpoint.
- **S1: the download re-checks eligibility.** The SHA must be an eligible
  pull-request head on this run, or reachable from the default branch, which
  is fetched alongside. A compromised poller can't queue a fork's commit.
- **S2: the token goes to github.com only.** The credential helper is keyed
  to `https://github.com` and answers only `protocol=https` with
  `host=github.com`. Redirects are off, and the file protocol is off for real
  fetches.
- **S4: queue work is bounded.** At most 1000 queue names are read per tick,
  and the poller's files are 1 MiB at most.
- **S5: failed attempts are spaced out.** A neutral result is retried at most
  six times, at growing intervals (5 minutes times the attempt count).
- **S7: the broker isn't treated as a CI workload.** It is named outside
  `helix-ci-*`, so the platform's gaming condition can't skip its
  socket-activated start and fail the socket. The timers are calendar-based,
  so a skipped start never re-fires at once.
- **Round 2: the poller's state stays small.** Every GitHub reply is reduced
  to the fields the eligibility rules read before it is returned or cached for
  its ETag (`KEEP` in `helix-ci-github.py`). `state.json` therefore stays a few
  hundred bytes per pull request. It used to cache whole objects of 10–25 KB
  each, which would break the poller's 1 MiB `LimitFSIZE` at about 40–100 open
  PRs. Fresh and cached replies are the same reduced objects, so eligibility
  does not depend on whether GitHub answered `304`. The shadow queue's
  directory descriptors are also opened `O_CLOEXEC`, and `make_dirs` opens the
  root with `O_DIRECTORY | O_NOFOLLOW` instead of a racy `lstat`.

### Activation (owner)

1. Confirm the App is installed on the enrolled repositories (hamLife and
   hamLights) with read-only `contents`, `metadata` and `pull_requests`,
   and that `nscd` is running (`systemctl is-active nscd`).
2. Set `helix.ci.shadow.enable = true;` and change the production line of
   `tests/invariants/helix-ci-shadow.nix` (a protected PR), then switch.
3. Check, within about two minutes:
   - `journalctl -u helix-token-broker` shows `minted a token for helix-ci-poll`;
   - `journalctl -u helix-ci-poll` shows `queued N`;
   - `journalctl -u helix-ci-shadow` shows a record line.
4. While a download runs, check `ps -eo args` as yourself: no token appears.
5. Roll back by setting it false and switching. Queued heads stay on the
   scratch image and are ignored.
