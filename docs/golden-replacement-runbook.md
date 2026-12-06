# Golden recovery replacement — attended cutover

Generation 75 was physically booted and returned to production on 7 December
2026. The protected closure and EFI boot entry are real. However, this old
generation also reactivates the retired Helix-owned hamology-backup.timer,
which is incompatible with infernalnexus independently owning NAS backup
scheduling. Its service did not execute during the observed recovery boot.

The target is a qualified post-migration closure. The old profile, GC root
and annotated Git tag must survive until the new closure has independently
booted and returned to production. No autonomous promotion or old-fallback
deletion is authorised by this runbook.

## Stage without replacing gen75

1. Use Claude Code on the physical Helix checkout, or another attended
   operator. Review the exact current main, production generation and closure.
   Keep unrelated local changes intact. Do not include pending Nixpkgs,
   MangoHud or greeter experiments in the recovery candidate.
2. First qualify the health-gate fix and candidate on Helix. Require
   helix-health --check PASS without internal shell errors, actual desktop and
   GPU acceptance, and matching /run/booted-system and /run/current-system.
   The candidate must be deployed from a reviewed commit, not an arbitrary
   local worktree. Record the complete immutable candidate path.
3. Confirm absent (not merely stopped) hamology-backup.timer and its service
   in the candidate's declared unit links; verify desktop Restic is intact.
   Confirm infernalnexus still owns its scheduled backups.
4. Before staging, run as root:
     helix-golden-recovery-status --verify-boot-entry
   Keep the existing helix-golden named profile and gen75 GC root unchanged.
5. Create a *separate* permanent GC root for the candidate, and register a
   new named Nix profile with the EXACT candidate closure using:
     sudo nix-env --profile /nix/var/nix/profiles/system-profiles/helix-golden-next --set ABSOLUTE_CANDIDATE
   Refuse pre-existing conflicting roots or profiles, or an unexpected
   profile/closure mismatch. Do not repoint helix-golden yet.
6. Regenerate the systemd-boot entries using the verified installed
   systemd-boot builder, with the running production closure as its argument.
   Follow the proven builder invocation documented in
   docs/golden-baseline-gen75.md; do not guess a new bootloader installer.
   Verify both old and new profile boot entries and their kernel/initrd
   artifacts on the ESP. Keep the normal production boot default.

## Real-machine acceptance

7. Reboot and explicitly select the new helix-golden-next menu entry.
   Verify /run/booted-system and /run/current-system BOTH match the exact
   staged candidate closure; desktop login, NVIDIA, storage, audio, Noita,
   Steam, network and relevant services work; helix-health --check succeeds.
   Verify hamology-backup.timer is not-found and Restic remains configured.
   Inspect boot logs for failures; record exact evidence.
8. Reboot into normal production. Verify its system closure, runtime health,
   backup ownership and both bootloader entries. A failed gate stops the
   cutover: gen75 stays pinned and bootable.

## Promotion only after the above passes

9. With explicit owner authorisation, create a scoped Git change updating
   configuration.nix goldenRecovery.closure, the chosen new gcRoot, current
   golden provenance documentation, annotated recovery Git tag and
   CHANGELOG.md. Do not use a source commit inferred solely from generation
   timestamps; record the actual deployment evidence. Review and run CI.
10. Deploy that reviewed reporting/configuration change using
    helix-deploy-isolated --execute and recheck production health. Preserve
    the old GC root. Then repoint the helix-golden named profile to the
    physically tested closure. Rebuild EFI entries, explicitly select the
    current named-profile generation's entry, and require:
      sudo helix-golden-recovery-status --verify-boot-entry
    to report PASS against the new closure. The status tool must not assume
    named profiles remain generation 1.
11. Exercise the final promoted boot entry if it differs from the staged
    entry, and prove a return to production. Only after this may the
    temporary staging profile, and (with explicit owner approval) obsolete
    gen75 protection, be retired. Record what was preserved or deleted.

## Failure and boundary rules

- No generation or GC root deletion, cleanup, or Nix garbage collection
  during qualification.
- Do not run hamology-backup --install-unattended from golden recovery.
- Do not rely on systemctl disable to change declarative NixOS /etc links.
- A currently running older golden snapshot may have an embedded status
  utility pointing to its older golden target; authoritative designation is
  checked from the newly deployed production reporting configuration.
- The golden recovery reporter is a recovery-readiness check; it remains
  deliberately separate from the normal runtime health gate.
- GitHub CI is not evidence of a successful physical boot or app acceptance.

Related: docs/golden-baseline-gen75.md, docs/survivability-contract.md
and GitHub issue #154.
