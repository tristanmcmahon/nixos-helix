# Golden recovery baseline: generation 82

## Designation and evidence

**Declared successor to generation 75**, selected after an independently
booted, post-NAS-migration recovery round trip on 7 December 2026.
The final `helix-golden` named-profile cutover and boot verification is an
**attended machine-side operation** and must be recorded before the new
permanent profile is considered verified. See
[the cutover runbook](golden-replacement-runbook.md) and issue #154.

| Property | Value / evidence |
| --- | --- |
| NixOS closure | `/nix/store/ln8f9sbkx7hc5wxlbp69waz73173sgfg-nixos-system-helix-26.05.12400.da6dc0e7b260` |
| NixOS system profile | `/nix/var/nix/profiles/system-82-link` at the time of qualification |
| Current named recovery profile | `/nix/var/nix/profiles/system-profiles/helix-golden` — to be repointed only after verified cutover |
| New permanent GC root | `/nix/var/nix/gcroots/helix-golden-gen82` — create and verify before repointing |
| Independently tested staging profile | `/nix/var/nix/profiles/system-profiles/helix-golden-next` |
| Independently tested staging GC root | `/nix/var/nix/gcroots/helix-golden-next` |
| NixOS version | `26.05.12400.da6dc0e7b260` |
| Kernel | `6.18.57` |
| NVIDIA | GeForce RTX 5080 detected; NVIDIA production pin 620.70.06 |
| Source Git revision | **Not cryptographically embedded** in this store closure; do not mistake the designation commit or matching Nixpkgs version for proof of the original source commit |
| Git recovery ref | Create a new `recovery/golden-gen82` tag on the reviewed *designation* commit after merge; keep `recovery/golden-gen75` intact |
| Historical fallback | Generation 75, `h5axsr0...`, retains its existing independent GC root and source tag during cutover |

## Real hardware evidence: 7 December 2026

1. The original `helix-golden` (generation 75) passed boot-entry, GC-root,
   store-path and ESP-artifact verification before any staging changes.
2. A separate GC root and named `helix-golden-next` profile were created
   for the exact generation-82 closure. Both old and new EFI entry files
   existed and their referenced kernel and initrd files were readable;
   the default remained `nixos-generation-82.conf`.
3. The owner booted **via the named staging entry**.
   `bootctl status` reported
   `Current Entry: nixos-helix-golden-next-generation-1.conf`.
   Both `/run/booted-system` and `/run/current-system` resolved to the
   exact `ln8f9sb...` closure.
4. The legacy `hamology-backup.timer` was inactive and not found as an
   enabled unit; its service was also not found. The Helix
   `restic-backups-helix.timer` remained enabled and scheduled.
5. `helix-health --check` returned PASS, `nvidia-smi -L` detected the
   RTX 5080, and systemd listed zero failed system units. The owner
   subsequently reported a return to production. Capture independent
   `bootctl`/health output on that return before final profile promotion.

This evidence proves the candidate is bootable and avoids the old
NAS-scheduling regression. It does not prove every application or disaster
recovery scenario was exercised, and the final `helix-golden` entry still
needs its own verification.

## Final promotion and retirement discipline

Follow [the attended cutover runbook](golden-replacement-runbook.md).
In particular, preserve the generation-75 GC root and historical tag;
do not accidentally delete a known escape hatch while changing the main
profile. Repointing a Nix named profile normally advances its generation,
so the verifier must read the **current named-profile generation** instead
of hard-coding a generation-1 boot entry.

A deployment of this declaration alone does not repoint `helix-golden` or
write bootloader entries. Until the live profile, GC root, checked boot entry
and this declared closure agree, golden recovery readiness can truthfully
report FAIL. That temporary reporting failure must not gate ordinary boot,
but it must be resolved and verified before the cutover is called finished.

**Outstanding machine-side steps:** confirm return-to-production boot entry
and health; create and verify permanent gen82 GC root; deploy reviewed
declaration; repoint named profile; rebuild EFI entries; verify the new
profile-generation entry and boot artifacts; boot it if different from the
staging entry; verify another return to production. Then record exact results
and only separately consider retiring old or staging protection.
