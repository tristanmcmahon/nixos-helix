# Golden recovery baseline: generation 75

**Historical recovery baseline.** The post-migration generation 82 has now
passed an independent staged recovery boot. Its promotion to the current
`helix-golden` designation is tracked in
[the generation-82 record](golden-baseline-gen82.md); generation 75 retains
its existing independent GC protection during cutover. The old closure's
NAS-timer hazard remains and is not silently repaired by the newer system.

Status: protected and successfully boot-tested on 2026-12-07, but **not yet
qualified as an unattended recovery environment**. The golden generation
still declaratively enables the retired Helix-owned NAS backup timer (see
safety finding below). This is a safety net, not an instruction to stay on
this generation — see `docs/roadmap.md` and the campaign's tracking for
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
- On 2026-12-07 the owner selected the dedicated `helix-golden` entry and
  booted it on physical hardware. Both `/run/booted-system` and
  `/run/current-system` resolved to the exact pinned `h5axsr0...` closure.
  The status tool was unavailable inside the older golden userspace; from
  the newer system, `sudo helix-golden-recovery-status --verify-boot-entry`
  reported the named entry, ESP artifacts, GC root, store path and profile
  all present, with readiness `PASS`.
- During that real boot, `hamology-backup.timer` was `active` and `enabled`.
  The corresponding service was inactive, and `journalctl -b -u
  hamology-backup.service` showed **no entries**. The owner stopped the
  timer and service; both then reported `inactive`. `systemctl disable`
  could not change the declarative symlink under the read-only `/etc`.
- The owner booted back to the normal production system (generation 82,
  closure `ln8f9sb...`) on 2026-12-07. Booted/current system pointers
  matched, the retired timer was `inactive` / `not-found`, and golden
  recovery readiness remained `PASS`. Generation 81 was independently
  identified as the prior post-migration `fsim42db...` closure.
- These are useful **boot-path and round-trip** tests, not a full
  application acceptance matrix or proof of unattended recovery safety.
  Do not silently promote a different golden closure on this evidence.

## Known gaps, honestly stated

- **Operational safety gap: retired NAS backup timer.** This older
  golden closure declaratively enables `hamology-backup.timer`, which was
  removed from the post-migration production configuration. The timer
  activates on a golden boot, even though the NAS now owns its own backup
  schedule. In the observed boot the service did not run, but future boots
  cannot assume that. If using generation 75 for recovery, promptly stop
  `hamology-backup.timer` and `hamology-backup.service`, check both are
  inactive, and inspect the current-boot service journal. Do **not** run
  `hamology-backup --install-unattended`; do not assume `systemctl disable`
  can modify the read-only NixOS `/etc`. Replace this golden baseline with
  a separately boot-tested, post-migration candidate before qualifying
  unattended evolution, retaining generation 75 until the new candidate
  is verified and replacement explicitly authorised.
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
