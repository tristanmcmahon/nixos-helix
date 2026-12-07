# Phase 1 — supervised NixOS 26.11 migration

Status: official 26.11 pin computed in CI and committed; evaluation/build and physical acceptance remain separate. No activation or reboot qualified. Base a5cd757f9ec4b90e36b853a9fad826290542c2f2 (Beta 1).
NixOS 26.11 released 2026-12-03; 26.05 security updates end after 2026-12-31.
Upstream: https://nixos.org/blog/announcements/2026/nixos-2611/ and
https://nixos.org/manual/nixos/stable/release-notes.

## Scope and hard constraints

Keep ordinary non-flake NixOS, no Home Manager, stateVersion 26.05, generated hardware module, all sibling-project boundaries, local uncommitted greeter edit, permanent gen82 named profile generation 2 and GC root, staged gen82 and historical gen75 protection. Gen75 is not equivalent unattended fallback. Never restore Helix-owned NAS timer. Do not merge PR #150 into this branch. No golden replacement, GC, automatic upgrades, boot counting enablement, or privilege/policy changes. Phase 1 is not Phase 4.

## P1.1 — Pin and evaluate (reproduction procedure)

The existing scripts/bump-nixpkgs.sh reads release.nix and calculates the unpacked Nix hash with nix-prefetch-url. Both release.nix and nixpkgs.json must change in one reviewed commit. Do not substitute an archive byte checksum for the unpacked hash. The exact release pin was computed by GitHub Actions and committed; see docs/nixos-2611-boot-compatibility.md. The procedure below documents how to reproduce or intentionally replace that pin; do not rerun it opportunistically on the migration branch.

For local qualification from Helix, use a fresh detached worktree, never stash/reset/clean or switch the active checkout. The committed release.nix and nixpkgs.json are already paired; omit the printf and bump steps unless intentionally selecting a different release. Confirm branch SHA from the draft PR and fetch it. Example (replace EXPECTED_SHA with the reviewed migration head, not the literal):

```bash
set -euo pipefail
repo="$HOME/Projects/nixos-helix"
expected=EXPECTED_SHA
[[ "$expected" =~ ^[0-9a-f]{40}$ ]]
git -C "$repo" -c core.hooksPath=/dev/null -c core.fsmonitor=false fetch origin refs/heads/migration/nixos-26.11
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$expected"
worktree=$(mktemp -d "$HOME/Projects/helix-2611.XXXXXXXX")
git -C "$repo" -c core.hooksPath=/dev/null -c core.fsmonitor=false worktree add --detach "$worktree" "$expected"
cd "$worktree"
test -z "$(git status --porcelain)"
# Modify only the release series, not stateVersion.
printf '{\n  nixosRelease = "26.11";\n  stateVersion = "26.05";\n}\n' > release.nix
./scripts/bump-nixpkgs.sh
git diff -- release.nix nixpkgs.json
```

Inspect exact release URL, full revision, hash and selected source. Require .git-revision matches the pin, selected lib release is 26.11, and no HELIX_NIXPKGS_PATH override. Review and commit the pair only on the migration branch; lease/check head before pushing. Keep isolated worktree for logs; no prune. Stop if any mismatch or unexpected diff.

## P1.2 — Source and compatibility review

Inspect exact pinned upstream systemd-boot module and builder: named profiles, EFI entry naming, default selection, configurationLimit, kernel/initrd retention, and bootCounting default. Current Helix system/boot.nix enables systemd-boot with configurationLimit 20; current reporter expects /boot/loader/entries/nixos-helix-golden-generation-2.conf and checks kernel/initrd existence. Verify the new implementation retains all named entries and correct closure init= path; the source compatibility helper is now implemented and fixture-tested. Physical ESP conversion remains unqualified; see the dedicated compatibility record. If any mismatch remains, stop. Do not enable boot counting yet. Check vendor/source provenance, NVIDIA 620.70.06 mkDriver API and kernel compatibility, OpenClaw, CUDA Ollama, Plasma/SDDM, Steam/Proton, hamCade/emulation, Restic, systemd, mounts and network. Fix only demonstrated incompatibilities. The proposed Pidgin replacement is separately documented in [messaging compatibility](nixos-2611-messaging.md); owner protocol acceptance is required before activation. Record explicit release-note applicability. Preserve stateVersion.

## P1.3 — Build gates (no activation)

Unset HELIX_NIXPKGS_PATH; run candidate quick and full gates in isolated checkout, then actual canonical production build using pinned release environment (not tests/build-configuration.nix). Record exact reviewed SHA, pin, evaluated option/unit deltas, complete closure path and NAR manifest, reduced/full distinction and warnings. For example:

```bash
unset HELIX_NIXPKGS_PATH
./scripts/dev-shell.sh --run './scripts/check.sh --quick'
./scripts/dev-shell.sh --run './scripts/check.sh --full'
source ./scripts/release-environment.sh
nix-build '<nixpkgs/nixos>' -A system --out-link ./migration-result
candidate=$(readlink -e ./migration-result)
printf 'Candidate: %s\n' "$candidate"
nvd diff /run/current-system "$candidate"
nix path-info --recursive --json "$candidate" > /tmp/helix-2611-closure.json
```

Build out-link protects the candidate while retained; no cleanup or GC. Do not execute candidate switch-to-configuration (even dry-activate uses sudo in existing rebuild.sh). A reduced green gate is not proof of production. Do not merge or activate until exact final SHA and closure requalified.

## P1.4 — Attended physical qualification (separate explicit live operation)

Before any activation: record current/booted/selected closures, bootctl status and entries, ESP headroom, previous production protection, golden gen82 exact closure/profile/root/entry/artifacts, staged and gen75 protections, backup freshness, NAS independence, active workload and maintenance timers. Check existing scheduled GC/optimise window; defer rather than change privileged configuration or run GC. Owner explicitly authorizes exact candidate closure and operation. Existing deploy helper follows main and executes candidate scripts; do not call it as an exact-SHA authority without separate reviewed procedure. Use owner-reviewed attended plan preserving previous production and verified recovery paths; no unattended trial. If any golden discrepancy or unexpected privilege/boot/storage effect, stop.

After approved activation and reboot, verify exact booted/current/selected closure, desktop login/lock/greeter, RTX 5080 driver/kernel, Vulkan/Proton/Noita and sustained workload, CUDA inference (not just API liveness), audio/controller, suspend/resume, mount/SSH/DNS, critical system and user services, hamCade/emulation, Restic timer and absent retired NAS timer. No user-manager skip can count as PASS. Verify golden still selectable, physically boot permanent gen82 with owner present and return to new production, preserving all roots and named profiles. Log checks and timings; no golden advancement. If any critical gate fails, stop promotion and use previously qualified attended recovery.

## Acceptance

Exact immutable pin, actual full closure, independently reviewed boot-builder compatibility, hardware acceptance and demonstrated return from gen82. Phase 1 remains incomplete until live evidence exists. Phase 0 PR is independent; no automated adoption, signing-key provisioning or repository settings changes are implicit in this migration.
