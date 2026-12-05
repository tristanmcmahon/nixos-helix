# Golden recovery baseline: generation 75

Status: protected (Phase 0 of the Generation Independence campaign, started
2026-11-30). This is a safety net, not an instruction to stay on this
generation — see `docs/roadmap.md` and the campaign's own tracking for
forward-deployment progress.

## Identity

| Field | Value | Basis |
| --- | --- | --- |
| Nix store closure | `/nix/store/h5axsr0kjd7037s0acn5y9zvsqy9p68i-nixos-system-helix-26.05.12400.da6dc0e7b260` | Verified: `readlink -f /nix/var/nix/profiles/system-75-link` |
| GC root | `/nix/var/nix/gcroots/helix-golden-gen75` | Created and verified 2026-11-30 via `nix-store --query --roots` |
| Source commit | `97ba7c88cb027bd93f7d36682d4b5ba941b6eb1e` ("Record Steam game FPS automatically and retain local MangoHud history", #140) | Verified by two independent signals, see below |
| Protected Git ref | `recovery/golden-gen75` (annotated tag) | Created 2026-11-30, points at the commit above |
| Generation number | 75, created 2026-11-27 16:22 NZDT | `ls -la /nix/var/nix/profiles/` mtime |
| NixOS release | `26.05.12400.da6dc0e7b260` | `nixos-version` on the running system |
| Nixpkgs revision | `da6dc0e7b26060f2f71ce3ef7088fb56ee44fa36` | Matches `nixpkgs.json` at commit `97ba7c8` exactly |
| Kernel | `6.18.57` | `uname -r` on the running system |
| NVIDIA driver | `620.70.06` | `nvidia-smi --query-gpu=driver_version` on the running system |

## Why `97ba7c8`, specifically

Not inferred from a single weak signal — three independent checks agree:

1. **Timing bracket.** `97ba7c8` was `main`'s tip continuously from
   2026-11-22 13:39:56 until PR #141 (`9dea6f9`) merged at
   2026-11-27 16:37:52. Generation 75 was installed at 16:22 that same
   day — squarely inside that 5-day window, 15 minutes before the next
   commit landed.
2. **Nixpkgs fingerprint match.** `nixpkgs.json` as committed at `97ba7c8`
   records revision `da6dc0e7b26060f2f71ce3ef7088fb56ee44fa36`. The running
   generation's actual resolved Nixpkgs revision (via
   `nix-instantiate --find-file nixpkgs` → `.git-revision`) is exactly the
   same string. A coincidental match would require a different commit with
   an identical Nixpkgs pin landing in the same narrow window, which the
   linear commit graph (`f65d46e` → `97ba7c8` → `9dea6f9`, no merges) rules
   out.
3. **Incident narrative.** `docs/mangohud-incident-2026-11-27.md` records
   directly: "Generation 75, installed 27 November at 16:22, predates PR
   #141," matching independently.

No commit hash is embedded in the running closure itself — Helix does not
currently bake a self-referential provenance marker into its own build, so
this identification rests on the above correlation rather than a single
cryptographic artifact. That gap is worth closing in a later, separate
change (out of scope for this campaign); it is not treated as uncertainty
here because three independent signals agree.

## Qualification evidence (narrow, real, not exhaustive)

- The owner manually switched to generation 75, rebooted, and confirmed
  Noita launches and displays correctly (`docs/mangohud-incident-2026-11-27.md`).
- This is the *only* documented functional test of this exact generation.
  It has not been run through the full acceptance matrix this campaign's
  Phase 3 defines for a *new* candidate. That asymmetry is intentional:
  generation 75 earns its status as a recovery baseline from being the
  last point the owner confirmed games worked, not from a formal gate.

## Known gaps, honestly stated

- **Bootloader entry unverified.** `/boot/loader/entries/` and
  `/boot/loader/loader.conf` are root-only; this session could not read
  them without `sudo`. Generation 75 being the currently *selected and
  running* generation makes it near-certain a systemd-boot entry exists,
  but "near-certain" is not "verified" — confirm directly with
  `sudo ls -la /boot/loader/entries/ | grep -i 75` before relying on this
  for an actual degraded-boot recovery.
- **Unexplained GC survival pattern.** Generation 72 (created 2026-11-09,
  21 days old as of 2026-11-30, not the current generation, not covered by
  any known GC root) survived the 2026-11-30 07:07 weekly GC run despite
  `nix.gc.options = "--delete-older-than 14d"`. Root cause not identified.
  Do not treat this as evidence that generation 75 is safe without the new
  `helix-golden-gen75` root — the mechanism protecting 72 is unidentified,
  not confirmed to apply to 75, and this file's whole purpose is to stop
  relying on unexplained good luck.

## Replacing or retiring this baseline

Per the campaign's engineering principles, this requires explicit owner
authorisation — not an agent's judgement that a newer generation "looks
good enough." When authorised: update the GC root, the Git tag, and this
file's Identity table together, and record the reason in `CHANGELOG.md`.
