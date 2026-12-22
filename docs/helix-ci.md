# Helix CI (Operation Captive Power)

Helix CI is planned to run routine CI for hamLife and hamLights in disposable
Cloud Hypervisor microVMs on Helix, side by side with hosted Actions. Every
VM has no network device, a read-only Nix-built root and a RAM-backed work
area. This page covers **increment 0**, host hardening, which is part of the
system configuration, and **increment 1**, the guest image and the recipe
registry, which are **build only**: the image is not imported by
`configuration.nix`, no unit is installed, no VM is booted, and nothing talks
to GitHub.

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
| `ci/recipes.nix` | The recipe registry: `hamlife-suite` and `hamlights-unit`. |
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

- `hamlife-suite` runs the image's trusted runner: a collection-only count,
  then a serial run with `CI=1` that reports runs and skips on its pipe. It
  does not run the repository's parallel `scripts/run-suite.sh`, which
  hosted CI uses, so skips are counted and no repository script is the
  runner (review M-B). Phase 5 compares the two. It needs user namespaces
  for its bubblewrap tests.
- `hamlights-unit` runs the image's trusted runner (collect, then run) and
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
  steps, user namespaces off except for `hamlife-suite`, and the BPF, perf,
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
  for `hamlife-suite`). It costs a kernel compile and should be booted, so it
  belongs with the increment 2 launcher.
- **Parity with hosted hamLife CI.** Hosted CI runs the parallel
  `scripts/run-suite.sh`; Helix runs the same discovery serially under the
  image's runner. Phase 5 Q1 must show they agree.
