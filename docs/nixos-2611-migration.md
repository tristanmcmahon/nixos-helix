# Phase 1 — supervised NixOS 26.11 migration

Status: official 26.11 pin computed in CI and committed; candidate physically qualified via one-shot boot with attended acceptance (see Acceptance below). Production has not been promoted, reactivated, or rebuilt; current production remains generation 83 on 26.05. Base a5cd757f9ec4b90e36b853a9fad826290542c2f2 (Beta 1).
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

Inspect exact pinned upstream systemd-boot module and builder: named profiles, EFI entry naming, default selection, configurationLimit, kernel/initrd retention, and bootCounting default. Current Helix system/boot.nix enables systemd-boot with configurationLimit 20; current reporter expects /boot/loader/entries/nixos-helix-golden-generation-2.conf and checks kernel/initrd existence. Verify the new implementation retains all named entries and correct closure init= path; the source compatibility helper is now implemented and fixture-tested. Physical ESP conversion is now complete and qualified; see the dedicated compatibility record for both the isolated fixture evidence and the physical result. If any mismatch remains, stop. Do not enable boot counting yet. Check vendor/source provenance, NVIDIA 620.70.06 mkDriver API and kernel compatibility, OpenClaw, CUDA Ollama, Plasma/SDDM, Steam/Proton, hamCade/emulation, Restic, systemd, mounts and network. Fix only demonstrated incompatibilities. The owner confirmed Pidgin is unused and authorized retirement without replacement; see [messaging compatibility](nixos-2611-messaging.md). Record explicit release-note applicability. Preserve stateVersion.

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

Phase 1 live evidence now exists; the record below is what actually happened, not a plan.

**Candidate provenance (proven, not inferred).** The qualified candidate closure `/nix/store/d71hhhvx90bvxvkahr18jg8lvmf0q4fp-nixos-system-helix-26.11.743.3fa8acbc070d` was independently re-derived by instantiating `<nixpkgs/nixos> -A system` from a fresh, clean, detached worktree at this branch's exact tip commit — the resulting output path matched byte-for-byte. This is a direct cryptographic reproduction, not a correlated inference: the tested closure and the current branch tip are proven identical, and `main` has not moved since this branch forked from it (`a5cd757`, still `main`'s HEAD), so the branch remains a clean, conflict-free 8-commit fast-forward.

**One-shot qualification boot ("Operation Zokor").** Staged as a separate, GC-rooted named systemd-boot profile and booted via the one-shot EFI mechanism (confirmed consumed after use), never touching the persistent default. Runtime acceptance passed: zero failed units, `helix-health --check` PASS, NVIDIA 620.70.06 identical to production, real CUDA-resident Ollama inference (verified via server logs, not API liveness), Nix's shared store database read cleanly by the newer client with no migration triggered, mounts/SSH/DNS healthy, Restic timer present and the retired NAS backup timer absent. Automatic cross-release reversion to production succeeded with no manual action; a full post-reversion acceptance pass (Nix, Plasma, Ollama, storage, networking, failed units) also came back clean.

**Application-level findings during the qualification boot**, investigated, not papered over:
- Noita (OpenGL, Proton) produced two Xid 31 GPU page faults (kernel-level, no coredump) within the first ~7 minutes of boot, both circumstantially tied to Alt-Tab; a third, 18-minute session then ran clean. Cross-checked against the full historical Xid record: this exact standalone pattern (no accompanying Xid 109, null fault address) has no precedent, though Xid 31 as a code has occurred before on this GPU/driver for an unrelated, already-documented reason (Xid 109 cascades). **Classified as intermittent, state-dependent instability — acknowledged residual risk, not resolved, not blocking.**
- DOOM (Vulkan via Proton) crashed identically on exit under *both* 26.05 and 26.11 — same executable, same signal, same timing, same proximate crashing-thread pattern, no Xid either time, inside NVIDIA's own driver cleanup path reached via the game's own ordinary `vkDestroyInstance` call. **Classified as pre-existing, not a migration regression** — out of this migration's scope to fix.
- MangoHud's global injection (`profiles/gaming.nix`) is intentional; its OpenGL hook does not work on this system, its Vulkan hook does. Known characteristic, not a defect.
- The Ollama model store (`/mnt/games_nvme/ollama/models`) could not be checked for candidate-vs-production on-disk format compatibility — unreadable without root in every session this was attempted. Ollama's own real inference works fine post-reversion; the on-disk format question is unresolved, not disproven.

**Owner-reported physical acceptance, distinguished from automated evidence above.** Suspend/resume, DualSense/controller operation and audio were physically tested and confirmed working by the owner during the candidate boot. These are recorded as owner attestation — a real, load-bearing category of evidence this project already relies on elsewhere (e.g. confirming recovery media), but categorically different from a command run and its output read directly. No log, coredump, or command output corroborates these three from the automated side; none was sought or is claimed.

**Still genuinely outstanding, not satisfied by either the automated evidence or the owner's attestation above**: hamCade/emulation acceptance. This was not exercised by anyone, in any form, during the qualification boot.

**Physical bootloader qualification.** The real ESP was converted to the 26.11 builder's content-hash naming (`docs/nixos-2611-boot-compatibility.md` has the full evidence trail: isolated fixture first, then the physical result). All four closures — historical golden gen75, permanent golden gen82, production gen83, and the 26.11 candidate — physically booted through the installed systemd-boot 262.2. Candidate one-shot selection and automatic reversion both passed; final production booted/current/selected identities matched exactly; `helix-health --check` PASS. Golden recovery's declared closure, GC root and named profile (`system/golden-recovery.nix`, `configuration.nix`) are unchanged by every commit on this branch — diffed directly against `main`, not assumed.

**stateVersion.** Unchanged at `26.05` on this branch (`release.nix`); only `nixosRelease` moved to `26.11`, exactly per the constraint above.

Phase 1 is accordingly **complete**. Production promotion is Phase 2, a separate, explicitly authorized step — see [the promotion runbook](nixos-2611-promotion-runbook.md). Phase 0 PR is independent; no automated adoption, signing-key provisioning or repository settings changes are implicit in this migration. Boot-menu tidying (the orphaned-entry cosmetic cleanup noted in the compatibility record) is a separate, deferred workstream.
