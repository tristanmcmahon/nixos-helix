# Golden recovery baseline: generation 82

**Status: physically qualified, permanently pinned, fully verified
7 December 2026.** Recovery campaign [issue #154](https://github.com/tristanmcmahon/nixos-helix/issues/154)
is closed. The record below describes the deployed machine, not a
pending cutover.

## Permanent identity

| Field | Verified value |
| --- | --- |
| Protected NixOS closure | `/nix/store/ln8f9sbkx7hc5wxlbp69waz73173sgfg-nixos-system-helix-26.05.12400.da6dc0e7b260` |
| Permanent named profile | `/nix/var/nix/profiles/system-profiles/helix-golden` |
| Named-profile generation | **2** |
| Permanent EFI menu entry | `/boot/loader/entries/nixos-helix-golden-generation-2.conf` |
| Permanent GC root | `/nix/var/nix/gcroots/helix-golden-gen82` |
| Kernel / NixOS | Linux 6.18.57 / NixOS 26.05.12400.da6dc0e7b260 |
| Hardware | NVIDIA RTX 5080 observed by `nvidia-smi -L`; qualified 620.70.06 driver pin |
| Latest production tested on return | Generation 83, `/nix/store/xjcam46vf9c81d9qx7if04q8mxg5prm7-nixos-system-helix-26.05.12400.da6dc0e7b260` |
| Annotated protection/designation tag | `recovery/golden-gen82`, targeting reviewed designation commit `0482f4c3246635dabcfad44ae846df915e344ea3` (#158) |
| Original build-source commit for gen82 | **Not independently established**; the designation tag must not be misrepresented as build-source proof |
| Historical extra fallback | Generation 75, independent `helix-golden-gen75` GC root and `recovery/golden-gen75` annotated tag remain intact |
| Staged qualification remains retained | `helix-golden-next` named profile and `helix-golden-next` GC root, independently boot-tested |

## Physical qualification — 7 December 2026

1. The original generation-75 `helix-golden` boot entry, protected
   closure, named profile and kernel/initrd artifacts passed preflight.
   Its old declaratively enabled Helix NAS backup timer was identified
   as unsafe for unattended recovery (see
   [historical incident record](golden-baseline-gen75.md)).
2. The known post-migration production generation-82 closure was
   pinned to a *separate* staged GC root and `helix-golden-next`
   named system profile. Both original and staged EFI entries were
   present with readable kernel and initrd files; normal production
   remained the boot default.
3. The owner physically selected the staged entry. Firmware reported
   `Current Entry: nixos-helix-golden-next-generation-1.conf`;
   `/run/booted-system` and `/run/current-system` both resolved
   to the exact gen82 closure. `helix-health --check` passed,
   NVIDIA RTX 5080 was detected and systemd had zero failed units.
   Retired `hamology-backup.timer` and service were `not-found`;
   Helix's `restic-backups-helix.timer` remained enabled.
4. The owner returned to normal production, created and verified
   `helix-golden-gen82` as a *separate permanent* GC root without
   touching the gen75 root, and deployed the reviewed designation
   commit from #158. The deployed status tool then named gen82
   as the intended golden baseline.
5. The owner repointed **only** the `helix-golden` named profile
   to the tested gen82 closure. Named-profile generation incremented
   from 1 to **2**. The standard systemd-boot builder regenerated
   its EFI entry. `helix-golden-recovery-status --verify-boot-entry`
   reported PASS for exact closure, GC root, named profile, store path,
   EFI entry and kernel/initrd artifacts. Normal production remained
   the default.
6. The owner physically selected the *final permanent* entry,
   `nixos-helix-golden-generation-2.conf`. Both booted/current
   paths matched gen82. Runtime health PASS; retired NAS backup
   timer `not-found`, desktop Restic `enabled`, zero failed
   system units. This proves the permanent named entry, not merely
   the staged entry, can boot.
7. The owner rebooted into production entry
   `nixos-generation-83.conf`: booted/current/system profile paths
   all resolved to `xjcam46...`; `helix-health --check` PASS.
   The final privileged `helix-golden-recovery-status
   --verify-boot-entry` reported **Golden recovery readiness: PASS**,
   named-profile generation 2, exact gen82 closure/GC root, valid
   store path and present EFI artifacts.
8. The annotated `recovery/golden-gen82` tag was pushed and
   independently verified on GitHub to point at the reviewed
   designation commit. Issue #154 was closed as completed.

## Limits and maintenance rules

This is demonstrated **NixOS boot fallback**, not proof of data
restoration after loss of the NAS. The independent off-NAS data copy,
encryption and restore drills described by
[survivability-contract.md](survivability-contract.md) remain distinct
qualifications.

A later baseline may be chosen only deliberately, after a separate
physical boot and successful return to production. The declaration
(`configuration.nix` and `system/golden-recovery.nix`), named-profile
target, permanent GC root, EFI entry, reviewed designation record and
this document must be kept consistent. The reporter derives the
current named-profile generation rather than assuming generation 1.

Do **not** run `hamology-backup --install-unattended` from an older
recovery generation. Do **not** remove generation-75 or staged gen82
protections as incidental cleanup. Retire any fallback only with
explicit owner approval; no garbage collection is required for
Beta 1.

The original [attended replacement runbook](golden-replacement-runbook.md)
remains available for a future separately qualified replacement.
