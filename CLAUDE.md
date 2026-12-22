# Working on Helix

Helix is one NixOS 26.05 workstation configured declaratively with ordinary
NixOS modules and the Nixpkgs release pinned in `nixpkgs.json` (bump it with
`scripts/bump-nixpkgs.sh`, in a PR). There are no flakes, no Home
Manager and no host framework. Read `docs/architecture.md` and `docs/survivability-contract.md` before
structural changes; they are the authority on ownership, recovery guarantees,
state, safety, and network rules.

## Rules

- Never edit or reformat `hardware-configuration.nix`; it is generated evidence.
- Never change `system.stateVersion` (`release.nix`); 26.05 is permanent.
- `configuration.nix` stays boring: imports, `helix.*` enables, assertions.
  Packages go in `packages/`; profiles compose packages plus policy.
- Services are loopback-only unless deliberately exposed. SSH is the only
  intended firewall opening.
- Infernalnexus (the NAS) is optional: nothing may make boot or
  `helix-health --check` depend on it. Disk mounts use `nofail`, and
  initialisers check `ConditionPathIsMountPoint` before touching a disk.
- Sibling projects (the arcade, Steam-library, NAS-service, network-policy and
  key-distribution repositories) own their own policy. Helix holds thin adapters only; never duplicate their authority.
- No secrets, tokens, passwords or keys in Git or the Nix store. Per-user state
  (logins, `~/.claude`, `~/.codex`, editor settings) stays mutable.
- Never write `/nix/store/...` paths into mutable user configuration. They
  break after garbage collection; use PATH-resolved commands.
- Automation may only repair what is deterministic, bounded and
  non-destructive. Partitioning, formatting, hardware identity and secret
  recovery need explicit human approval.
- Pin every custom fetch with a fixed hash and record it in
  `docs/custom-packages.md`.
- Add an invariant under `tests/invariants/` when an incident reveals a durable
  rule, not to mirror implementation details. Keep docs in step: `check-docs.py`
  verifies some cross-file facts.

## Experimentation, recovery and promotion — 2026-11-27 lesson

Helix is a gaming computer **and** an engineering playground. The owner is
comfortable occasionally breaking the running system while learning. Do not
treat "never break the computer" as a requirement or replace engineering
judgement with a blanket ban on risky mechanisms.

Separate two operations explicitly:

- **Experiment:** work in a branch, state the hypothesis and uncertainty,
  choose the smallest meaningful test, predict what can break, identify a
  known-good NixOS generation and a recovery procedure before activation.
  With the owner's permission, temporary activation or deliberate breakage is
  fine. Record what actually happened, including negative results. A failed
  experiment can be a successful investigation.
- **Promote to normal use:** require evidence from *that candidate* that the
  relevant functionality works on Helix. Passing CI, evaluation, a closure
  build, or `helix-health --check` does not prove that Steam/Proton games
  start, display a window, or capture FPS. Keep experimental branches out of
  `main` until the owner and evidence justify promotion.

For changes to Steam/Proton startup, FHS/pressure-vessel, loader environment,
graphics instrumentation, or game launch hooks:

1. Preserve the currently working configuration and a bootable recovery
   generation; avoid automatic GC while evaluating an experiment.
2. Test in stages. First verify that any new launch interception is an
   identity/pass-through operation, before attaching MangoHud or changing
   the game command. Observe the actual arguments, architecture and runtime
   boundaries instead of assuming they survive.
3. Verify Steam starts, Noita starts **and displays**, and at least one
   previously working Vulkan title still launches. Verify new CSVs for any
   claimed logging functionality. An automatic Noita claim requires a fresh
   Noita CSV **without** a manually configured per-game override.
4. If a stage fails, isolate the failure rather than stacking speculative
   changes. Roll back to the known-good system when the experiment is over.
   Do not call a rollback a fix for repository `main`: ensure `main`
   remains or is restored to a qualified configuration before routine updates.
5. Do not rewrite mutable Steam game launch preferences or duplicate hamSteam
   ownership as an incidental shortcut; any intentional integration with
   that sibling project requires explicit scope and a separate review.

An experiment may use `LD_PRELOAD`, `STEAM_GAME_LAUNCH_SHELL` or another
risky mechanism deliberately: these are **not forbidden**. Their inclusion
requires honest labelling, staged validation and a recovery path, not a
fictional guarantee that they cannot cause trouble. Once a risk is understood,
the owner may decide it is worthwhile.

See `docs/mangohud-incident-2026-11-27.md` for the actual regression and
its observed recovery. Be a competent experimental collaborator, not either
a reckless improviser or an overprotective custodian.

## Validation

```bash
./scripts/dev-shell.sh --run './scripts/check.sh'   # static checks + evaluation + invariants
./scripts/rebuild.sh dry-build                       # build the candidate
./scripts/dev-shell.sh --run './scripts/check.sh --full'   # release gate (builds the system closure)
```

`rebuild.sh test|boot|switch` refuses a dirty checkout, or one that does not
contain the running system's recorded revision
(`/run/current-system/etc/helix/configuration-revision`) or reviewed
`origin/main`; `HELIX_ALLOW_EXPERIMENT=1` is the deliberate experiment bypass.
A bare `nixos-rebuild` cannot build a system (`services/maintenance.nix`);
`sudo nixos-rebuild switch --rollback` still works (`tests/bare-rebuild-guard.sh`).

Activation is always the user's explicit decision. Do not run
`./scripts/rebuild.sh test` or `switch` (or `nixos-rebuild`, garbage collection,
or Nixpkgs pin bumps) unless asked. After a requested `test`, run
`helix-health --check`. Evaluation and builds do not prove hardware works; see
`docs/hardware-validation.md`.

## Working loop

Before handing work back, iterate without being asked:

1. Implement the change.
2. Validate: `check.sh`, evaluation, and builds of the touched packages.
3. Review your own diff adversarially (`/code-review` at high effort):
   correctness, regressions, stale checks or docs, simpler alternatives.
4. Fix what the review finds and validate again. Measure claimed gains and
   revert changes that do not earn their complexity. Repeat until a pass
   finds nothing worth changing.
5. Hand back once: what changed, what was verified and how, what only Helix
   can verify (with the exact command), and anything still uncertain.

## Conventions

- Nix is formatted with `nixfmt` and linted with `deadnix` and `statix`. Shell
  is `shellcheck`-clean and uses `set -euo pipefail`.
- Comments explain why, in full sentences, matching the surrounding modules.
- Work on a branch and open a pull request; `main` changes through PRs.
