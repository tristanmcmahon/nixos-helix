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

## Phase 1: the permanent recovery mechanism

Beyond the Phase 0 GC root (which protects the closure's *data* but not a
boot menu entry — these are genuinely separate things, confirmed by reading
the actual `systemd-boot` entry-generation logic this system runs), the
golden baseline uses NixOS's own named sub-profile support: a generation
registered under `/nix/var/nix/profiles/system-profiles/helix-golden` gets
a permanent, uniquely-named systemd-boot entry
(`nixos-helix-golden-generation-1.conf`) that every future bootloader
regeneration preserves regardless of the main `system` profile's generation
count or age — because the entry-generator computes its "which entries to
keep" set from every registered profile, not just `system`'s own last-20.
No new daemon, no custom boot-entry scripting, bounded storage (one extra
kernel+initrd copy on the ESP).

`helix.goldenRecovery` (`system/golden-recovery.nix`) declares the intended
state (profile name, closure, GC root) and installs
`helix-golden-recovery-status`, a read-only reporting command surfaced
through `helix-health`'s plain report — deliberately *not* `helix-health
--check`, per `docs/survivability-contract.md`'s recovery-readiness plane:
a degraded or unconfigured golden baseline must never gate ordinary boot or
promotion. The module only declares and reports; creating the profile and
regenerating the bootloader both need root, so they're manual, deliberate
commands, not something this module or an agent does on its own:

```bash
sudo nix-env --profile /nix/var/nix/profiles/system-profiles/helix-golden \
  --set /nix/store/h5axsr0kjd7037s0acn5y9zvsqy9p68i-nixos-system-helix-26.05.12400.da6dc0e7b260
sudo /nix/store/cx7ar109kmn8flbm9i4fdc63msf2s3gs-systemd-boot/bin/systemd-boot /run/current-system
```

The second command only regenerates boot entries and `loader.conf`'s
default pointer; it does not touch `/nix/var/nix/profiles/system`,
re-register anything as current, or restart services. Verify afterward:

```bash
sudo helix-golden-recovery-status --verify-boot-entry
sudo cat /boot/loader/entries/nixos-helix-golden-generation-1.conf
```

## Replacing or retiring this baseline

Per the campaign's engineering principles, this requires explicit owner
authorisation — not an agent's judgement that a newer generation "looks
good enough." When authorised: update the GC root, the Git tag, and this
file's Identity table together, and record the reason in `CHANGELOG.md`.
