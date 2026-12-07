# Helix NixOS configuration

The Beta 1 release scope, acceptance evidence, known limitations and
exact-commit tagging procedure are in [Beta 1 release qualification](docs/beta-1-release.md).
Release notes are in the [changelog](CHANGELOG.md). Creating a release tag
requires the **local full release gate on the exact candidate commit**;
ordinary pull-request CI alone is insufficient.

This is the canonical configuration for Helix, a NixOS 26.05 workstation with
Plasma 6 and an NVIDIA RTX 5080. It uses
ordinary NixOS modules and a Nixpkgs release pinned in `nixpkgs.json`: no flakes, Home Manager, or a
host framework. A narrow repository-owned overlay
selects the immutably pinned first-party OpenClaw package.

The active configuration includes workstation, development, gaming, console emulation,
a separate hamCade arcade integration, and local LLM profiles, plus a Netdata child that streams metrics to Infernalnexus. Ollama runs
on `127.0.0.1:11434`; SSH is the only service intentionally exposed through the
firewall. Hardware support includes PipeWire, Bluetooth, native DualSense
support, redistributable firmware, NVIDIA 620.70.06 open kernel modules, ckb-next for the
Corsair K70, and fan control.

## Repository layout

```text
configuration.nix          module imports, helix.<feature>.enable choices, assertions
hardware-configuration.nix generated facts for the currently installed system
config/                    host facts (helix.nix, infernalnexus.nix) and assets
lib/                       helpers for repeated module patterns
hardware/                  device and driver policy
desktop/                   Plasma, browsers, applications, and theme
system/                    boot, users, networking, NAS, and storage
services/                  OpenSSH, Netdata, backups, OpenClaw, and maintenance
profiles/                  optional features behind helix.<feature>.enable options
packages/                  base package set and custom package definitions
shell/                     interactive shell and Git client integration
scripts/                   checks, rebuilds, updates, and the reinstall suite
tests/                     evaluation invariants and feature-disabled tests
vendor/                    byte-for-byte sibling snapshots (vendor/sources.json)
docs/                      focused operating guides
```

`hardware-configuration.nix` is generated machine evidence. Do not edit or
reformat it during ordinary changes.

## Routine operation

When the normal Helix checkout is on an experimental branch or contains
uncommitted work, **do not stash or clean it** merely to deploy reviewed
`main`. Use the independent, attended
`helix-deploy-isolated --execute` path documented in
[operations](docs/operations.md#deploy-reviewed-main-while-the-canonical-checkout-is-dirty).
That command is installed declaratively after the first bootstrap and leaves
the active checkout's tracked and untracked files untouched.


Run fast validation without activating or building the complete workstation:

```bash
./scripts/dev-shell.sh --run './scripts/check.sh'
```

Build the complete candidate separately when the change warrants it:

```bash
./scripts/rebuild.sh dry-build
```

Release qualification uses the explicit expensive gate:

```bash
./scripts/dev-shell.sh --run './scripts/check.sh --full'
```

Pull-request CI runs static checks and evaluation against the pinned Nixpkgs;
it does not build the system closure. Run the `--full` gate on Helix before
tagging an alpha. The closure includes a source build of Node.js (OpenClaw needs
a bundled SQLite) that no binary cache provides. Helix builds it once and reuses
it until one of its inputs changes, which a Nixpkgs bump can do; a GitHub-hosted
runner timed out compiling it, so the Release CI workflow is manual-only.

After reviewing a change, temporary and persistent activation remain explicit:

```bash
./scripts/rebuild.sh test
./scripts/rebuild.sh switch
```

`test` changes the running system until reboot; `switch` also selects the new
boot generation. If a generation fails, choose an older one from systemd-boot
or use `sudo nixos-rebuild switch --rollback` from a working generation.

Native weekly garbage collection deletes generations older than 14 days, and
weekly store optimisation hard-links identical store files.

For normal maintenance:

- `helix-health` prints a compact workstation report; `helix-health --check` is
  the runtime gate.
- `helix-update` fast-forwards to reviewed `main`, then validates, builds,
  diffs, tests and switches. It never runs garbage collection. Nixpkgs updates
  are pull requests made with `./scripts/bump-nixpkgs.sh`; a weekly workflow
  proposes one with a version summary.
- Restic backs up home, secrets and machine identity to Infernalnexus nightly;
  see [docs/backup.md](docs/backup.md).
- `helix-git-credential-repair` repairs GitHub HTTPS authentication without
  pinning `gh` to a garbage-collectable store path.
- `helix-theme list|current|random|NAME` inspects and switches appearance.
- `helix-zed-agent-setup` registers the packaged Claude Code ACP adapter in
  Zed. OpenClaw exposes a separate `helix-openclaw-mcp` host adapter; MCP
  client registration policy is owned outside this repository.

Every `helix-*` command accepts `--help`.

## Installed-system compatibility

Helix was freshly installed on NixOS 26.05, and its permanent compatibility
floor is `system.stateVersion = "26.05"`. Future Nixpkgs upgrades must not raise
that value. The backup, restore, and hardware-continuity tools remain available
for disaster recovery and any deliberately planned future reinstall; see
[docs/reinstall.md](docs/reinstall.md).

## Focused guides

- [Changelog](CHANGELOG.md)
- [Architecture and ownership](docs/architecture.md)
- [Survivability and reconstruction contract](docs/survivability-contract.md)
- [Normal installation and recovery](docs/installation.md)
- [Routine backups](docs/backup.md)
- [Reinstall and recovery](docs/reinstall.md)
- [Hardware validation](docs/hardware-validation.md)
- [Monitoring and fan control](docs/monitoring.md)
- [Infernalnexus NAS](docs/nas.md)
- [NAS-first emulation](docs/emulation.md)
- [Profiles and package boundaries](docs/profiles.md)
- [Battle.net and World of Warcraft via Lutris](docs/battlenet.md)
- [Local development](docs/local-development.md)
- [Graphite + Fern appearance](docs/theme.md)
- [Health, updates, Nixpkgs and OpenClaw pins, GC, and memory](docs/operations.md)
- [Media applications](docs/media.md)
- [Self-benchmarking](docs/benchmarking.md)
- [Custom package pins](docs/custom-packages.md)
- [1Password integration](docs/onepassword.md)
- [NVIDIA Xid 109 case file](docs/xid109.md)
- [Current golden recovery: generation 82](docs/golden-baseline-gen82.md)
- [Historical golden baseline: generation 75](docs/golden-baseline-gen75.md)
- [Beta 1 release qualification](docs/beta-1-release.md)
- [Generation Independence campaign handoff](docs/generation-independence-handoff.md)
- [Evaluation and consolidation roadmap](docs/roadmap.md)

Repository branch hygiene is deliberately conservative. Preview branches that are
already merged into `origin/main` with:

```bash
./scripts/prune-merged-branches.sh
```

Delete only those proven-merged branches with `--delete`; release and rollback
branches are always preserved, as are branches with open pull requests.

Hardware evaluation and builds do not prove physical devices work. Use the
hardware checklist after temporary activation and before switching.
