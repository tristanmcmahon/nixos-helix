# Helix CI (Operation Captive Power)

Helix CI is planned to run routine CI for hamLife and hamLights in disposable
Cloud Hypervisor microVMs on Helix, side by side with hosted Actions. Every
VM has no network device, a read-only Nix-built root and a RAM-backed work
area. This page covers **increment 1** only: the guest image and the recipe
registry. They are **build only**. Nothing is imported by `configuration.nix`,
no unit is installed, no VM is booted, and nothing talks to GitHub.

The design and the independent security review are kept outside this
repository. Increment 1 folds in the review findings listed below.

## Files

| File | Purpose |
|---|---|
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
| No secrets | No credential is configured; the closure has no secret-shaped file name, private-key block (except 12 published gnutls self-test keys, pinned by hash) or GitHub-token-shaped value. | `ci/audit.py` (build) |
| No owner paths | Nothing references the owner's home, the NAS or game mounts, Helix CI host state or the host configuration. | `ci/audit.py` (build), invariant (no host filesystems) |
| No networking | No interfaces, DHCP, wireless, networkd, NetworkManager, resolver or ssh daemon; no `ip=` parameter; dhcpcd, NetworkManager and sudo are forbidden closure dependencies. | invariant (eval), `system.forbiddenDependenciesRegexes` (build), `ci/audit.py` (build) |
| No setuid or setgid binaries | `security.enableWrappers = false`, `security.wrappers = {}`, no sudo or polkit; no file in the closure has a setuid or setgid bit. | invariant (eval), `ci/audit.py` (build) |
| An unprivileged test user | `ci` has uid and gid 1000, no groups, a locked password and no login. Steps run through `setpriv --no-new-privs` with an empty capability bounding set, in a cgroup that is killed after every step. Only guest root can open the result disk. | invariant (eval), fixtures |
| A small kernel surface | The stock pinned kernel (never compiled here; KVM and netfilter are modules in it, not built in). The guest carries only 12 modules (virtio, erofs, overlay, autofs4, loop, efivarfs); the supervisor disables module loading and io_uring before any step, and turns user namespaces off unless the recipe needs them. Unprivileged BPF, perf and ptrace are restricted. | `ci/audit.py` module allow-list (build), invariant (eval) |

## Recipes and the test-count floor

Each recipe pins its repository by name and numeric id, the `.github/workflows`
trees whose hosted CI it reproduces, `reviewedRunnerBlobs` (git blob ids for
the files that decide how tests are found, run or counted) and `mustBeAbsent`
(`conftest.py`, `setup.cfg`, `sitecustomize.py` and `usercustomize.py`, at
the root and under `tests/`). A mismatch refuses the job before any
candidate code runs, and the result is `action_required`. `timeoutSec`
bounds the whole recipe; `cpuFloorUsec` lets the host tell starvation from a
real timeout (M8; initial values, calibrated in Phase 5). A pinned runner is executed from its pinned blob, written
into a root-owned directory, not from the checkout.

- `hamlife-suite` runs a collection-only count with the image's trusted
  runner, then the pinned `scripts/run-suite.sh` (`CI=1`, 4 workers). Its
  count is the runner's own last stdout line and must equal the collected
  count. It needs user namespaces for its bubblewrap tests.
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
deliberate liar: the pipe is inherited by the test process, and a pinned
suite runner's summary line can be overwritten by test code running as the
same uid.

## Review findings this increment addresses

- **B2 and H1 (supervisor side).** The input is a git bundle on a raw disk.
  The host never checks out a candidate tree. The guest clones the bundle as
  `ci` with hardened git, then guest root verifies S and T from the raw
  commit object, with replace objects off, and prints them on the console
  before any candidate code runs. The host side is increments 2 and 4.
- **B3.** Pinned runner files, runners executed from pinned blobs or from the
  image, a counting channel the candidate does not author by default, the
  collected-count match, and the restatement above.
- **M3.** Minimal module set, module loading and io_uring disabled before
  steps, user namespaces off except for `hamlife-suite`, and the BPF, perf,
  ptrace, kptr and dmesg restrictions.
- **M4 (format).** Strict typing, no floats, no duplicate keys, exact key
  sets, and an empty step list never passes. The host parser itself is
  increment 2.
- **H7 (guest side).** Raw-only disk formats, framed input, and a
  second-boot refusal. Explicit `image_type=raw` and ending the job on reset
  belong to the launcher (increment 2).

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
- **hamLife's interpreter flags.** The pinned `run-suite.sh` starts `python3`
  from the image's PATH, but without `-I`: its workers need the checkout on
  `sys.path`, and the script cannot be changed here.
- **Skips under run-suite.** The suite runner's summary line has no skip
  count, so `tests_skipped` is null for `hamlife-suite`.
