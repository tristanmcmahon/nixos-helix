# NixOS 26.11 production promotion — attended procedure (Phase 2)

Phase 1 (pin, build, isolated and physical bootloader qualification, one-shot
candidate boot with attended acceptance) is complete and recorded in
[nixos-2611-migration.md](nixos-2611-migration.md). This document is Phase 2:
actually making the 26.11 candidate the persistent production default. It has
not been executed. Nothing here authorizes itself — each stage still needs
the owner's explicit go-ahead, and a failed gate stops the whole procedure.

## Current state this procedure assumes

| Role | Closure | Status |
| --- | --- | --- |
| Production (persistent default) | `xjcam46...-26.05.12400.da6dc0e7b260` (gen 83) | Unchanged throughout Phase 1 |
| Golden | `ln8f9sb...-26.05.12400.da6dc0e7b260` (gen 82) | Unchanged; physically re-verified bootable |
| Golden (historical) | `h5axsr0...-26.05.12400.da6dc0e7b260` (gen 75) | Unchanged; physically re-verified bootable |
| 26.11 candidate | `d71hhhv...-26.11.743.3fa8acbc070d` | Qualified; provenance proven identical to `migration/nixos-26.11`'s tip |

`main` has not moved since the migration branch forked from it — the branch
is a clean, conflict-free fast-forward. Re-confirm this is still true
immediately before Stage 1; if `main` has moved, stop and get the drift
reviewed before continuing, don't rebase opportunistically.

## Stage 1 — merge the migration branch to `main` (git only, no system effect)

This stage changes the reviewed source of truth. It does not build, activate,
or touch any running system.

```bash
git fetch origin main migration/nixos-26.11
git merge-base --is-ancestor origin/main origin/migration/nixos-26.11 || { echo "STOP: main has moved, needs review first"; exit 1; }
gh pr checks <the-26.11-migration-PR-number>   # must all be green
```

With explicit owner approval, merge (fast-forward, no merge commit needed
given zero drift) and push to `main`. This is the only part of this
procedure that is a plain `git` operation; everything after this point is a
real system change and gets its own separate gate.

## Stage 2 — build from merged `main`, confirm it's the exact qualified closure

```bash
cd ~/Projects/nixos-helix   # or a fresh clean checkout of main
git pull
unset HELIX_NIXPKGS_PATH
source ./scripts/release-environment.sh
nix-instantiate '<nixpkgs/nixos>' -A system
# Compare the resulting .drv's output against the already-qualified closure:
nix-store --query --outputs <the .drv path above>
# MUST equal: /nix/store/d71hhhvx90bvxvkahr18jg8lvmf0q4fp-nixos-system-helix-26.11.743.3fa8acbc070d
```

If the output path differs even slightly, **stop** — something changed
between what was qualified and what `main` now produces, and the gap needs
explicit review before any activation. Do not assume a differing closure is
"close enough."

```bash
./scripts/dev-shell.sh --run './scripts/check.sh --full'
nvd diff /run/current-system /nix/store/d71hhhvx90bvxvkahr18jg8lvmf0q4fp-nixos-system-helix-26.11.743.3fa8acbc070d
```

## Stage 3 — attended activation (the actual consequential step)

Follow the repo's standard change model exactly — test before switch, health
check before persisting:

```bash
# Protect the current production generation as a fallback BEFORE switching anything:
sudo install -d -m 0755 /nix/var/nix/gcroots
sudo ln -sfT /nix/store/xjcam46vf9c81d9qx7if04q8mxg5prm7-nixos-system-helix-26.05.12400.da6dc0e7b260 \
  /nix/var/nix/gcroots/helix-known-good

sudo /nix/store/d71hhhvx90bvxvkahr18jg8lvmf0q4fp-nixos-system-helix-26.11.743.3fa8acbc070d/bin/switch-to-configuration test
/nix/store/d71hhhvx90bvxvkahr18jg8lvmf0q4fp-nixos-system-helix-26.11.743.3fa8acbc070d/sw/bin/helix-health --check
# Only if that's clean:
sudo nix-env --profile /nix/var/nix/profiles/system --set /nix/store/d71hhhvx90bvxvkahr18jg8lvmf0q4fp-nixos-system-helix-26.11.743.3fa8acbc070d
sudo /nix/store/d71hhhvx90bvxvkahr18jg8lvmf0q4fp-nixos-system-helix-26.11.743.3fa8acbc070d/bin/switch-to-configuration switch
```

Do **not** combine this with re-running the bootloader builder as a separate
"let's also tidy the ESP" step — the candidate's own activation already
regenerates its boot entries via its own builder as part of `switch`. The
ESP is already in the new content-hash scheme from the Phase 1 physical
conversion; this activation does not change that scheme again, it just adds
this generation's own entry to it exactly as every other promotion would.

## Stage 4 — post-activation acceptance (real production, not a throwaway boot)

Everything already checked during the one-shot qualification boot, plus the
items Phase 1 left genuinely open, plus a cheap re-confirmation of the three
items the owner physically attested to during Phase 1 (real evidence, but
worth one more look now that this generation is permanent, not disposable):

- [ ] Booted/current/selected identity match, `helix-health --check` PASS (repeat, now as the persistent default, not one-shot).
- [ ] Suspend/resume — owner-confirmed working during Phase 1's qualification boot; re-confirm once now it's the persistent default.
- [ ] DualSense/controller input — owner-confirmed working during Phase 1; re-confirm once.
- [ ] Audio — owner-confirmed working during Phase 1; re-confirm once.
- [ ] **hamCade/emulation acceptance — still genuinely untested by anyone, in any form.** Smoke test, read-only, no changes to hamCade's own state:
      ```bash
      hamcade --help
      hamcade audit          # read-only; confirms the audit/library pipeline runs under 26.11
      hamcade launch         # confirms the frontend (ES-DE) actually starts and displays
      ```
      Per `docs/architecture.md`'s sibling-project boundary, this only confirms Helix's thin
      adapter still works — it is not a hamCade application-policy review, and any
      hamCade-side defect found belongs to that project, not this migration.
- [ ] **Ollama model manifests — read-only, privileged inspection**, closing the gap every prior unprivileged attempt hit:
      ```bash
      sudo find /mnt/games_nvme/ollama/models -newer /run/booted-system
      sudo find /mnt/games_nvme/ollama/models/manifests -type f -exec sudo cat {} \; | head -c 2000
      sudo -u ollama ollama list   # confirms the service account itself still sees every model
      ```
      This only inspects; it does not re-pull, re-tag, or rewrite anything. A clean result
      (no manifest files newer than this boot, `ollama list` unchanged from before) closes
      the on-disk-format question Phase 1 left open; any actual corruption found here is a
      new finding, not an assumption to resolve on the spot.
- [ ] Desktop login/lock/greeter, a real Vulkan title, a real OpenGL title, CUDA inference (already proven, re-confirm once).
- [ ] Golden (gen82) still independently selectable: physically boot it, confirm, return to the new production.

If any of these fail, this is now a production regression, not a qualification finding — stop promotion-adjacent work and use the recovery procedure below. Do not use a failure here as license to patch the underlying application defect (Noita, DOOM, or anything else already classified as pre-existing/out of scope) as part of this promotion — that is separate work with its own review, not a migration-scope change.

## Recovery if promotion fails at any stage

**Stage 1 (git only):** nothing to recover — no system was touched. Revert the merge commit on `main` if needed, or simply don't proceed to Stage 2.

**Stage 2 (build/diff, no activation):** nothing to recover — still read-only.

**Stage 3/4 (after `switch`):**

```bash
sudo nix-env --profile /nix/var/nix/profiles/system --set /nix/store/xjcam46vf9c81d9qx7if04q8mxg5prm7-nixos-system-helix-26.05.12400.da6dc0e7b260
sudo /nix/store/xjcam46vf9c81d9qx7if04q8mxg5prm7-nixos-system-helix-26.05.12400.da6dc0e7b260/bin/switch-to-configuration switch
```

This is exactly the `helix-known-good` fallback protected before Stage 3 — the same pattern `helix-deploy-isolated.sh` already uses for every ordinary promotion, not a special case invented for this migration.

**If the running system won't boot at all:** golden (gen82) and the historical gen75 are both still independently bootable and untouched by anything in this procedure — select either from the firmware menu.

## Explicit rollback conditions (stop and recover, don't push through)

- The re-instantiated closure in Stage 2 doesn't exactly match the qualified one.
- `switch-to-configuration test` or `helix-health --check` fails in Stage 3.
- Any Stage 4 acceptance item fails, especially hamCade/emulation (never tested by anyone) or the Ollama manifest inspection turning up anything unexpected.
- Golden (gen82) is not independently selectable after the new production boots.
- Noita's Xid 31 instability becomes *more* frequent or *less* intermittent than observed during qualification (a qualitative change in the acknowledged risk, not just its continued existence).

## Residual risks carried into production, knowingly, not silently

- Noita: intermittent, state-dependent Xid 31 GPU faults, root cause not resolved, acknowledged and accepted as a residual risk by the owner, not blocking promotion.
- DOOM: exit-time SIGSEGV inside NVIDIA's own driver cleanup, confirmed pre-existing on 26.05 too — not introduced by this migration, not fixed by it either.
- Ollama's on-disk model store format compatibility across the 0.40.3 → 0.40.17 version jump was never confirmed (permission-blocked in every attempt) — inference itself works, the on-disk format question is open.
- MangoHud's OpenGL instrumentation path doesn't work on this system (Vulkan does) — a known characteristic, not something this migration changes or fixes.
- Boot-menu tidying (harmless orphaned content-hash entries from any future legacy-builder rollback) remains a separate, deferred workstream — explicitly not part of this procedure.

## Boundary rules

No garbage collection, generation deletion, or profile removal during this
procedure or its qualification window. Do not retire gen75's or gen82's
protection as incidental cleanup — that requires its own separate, explicit
owner authorization, unrelated to this migration. GitHub CI going green is
evidence toward promotion, not a substitute for Stage 4's physical
acceptance. A completed Stage 1 merge is not itself permission to proceed to
Stage 3 — each stage's gate is independent.
