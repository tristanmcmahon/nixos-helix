# Helix autonomy contract — Phase 0 draft

Baseline: a5cd757f9ec4b90e36b853a9fad826290542c2f2 (v0.3.0-beta.1). No production authorization is issued by this contract or its fixtures.

AC-001 proposer cannot authorize; AC-002 candidate cannot alter governing policy; AC-003 bind exact source, inputs and production closure; AC-004 unknown effects fail closed; AC-005 missing evidence is never PASS; AC-006 one activation engine; AC-007 preserve prior production; AC-008 preserve all golden protections; AC-009 distinguish boot from data recovery; AC-010 preserve sibling ownership; AC-011 defer during use/freeze; AC-012 reconcile interrupted transactions before promotion; AC-013 preserve owner manual path; AC-014 owner alone expands policy; AC-015 Phase 0 never activates.

## Policy semantics

Observe/propose are unprivileged. DENY dominates OWNER_REVIEW, UNQUALIFIED, DEFER and SHADOW_ELIGIBLE in that order. No decision authorizes activation. Only documentation with independently established unchanged evaluated configuration and production closure is positively classified. Unknown effects deny; missing/stale evidence is unqualified. Owner review is escalation, not an override.

## Independent enforcement

Owner approves policy and verifier digest using independently held keys. Select immutable verifier outside candidate checkout, environment and PATH. Candidate cannot access signing keys, collector credentials, privileged deployment socket or evidence storage. CI is evidence only. Evaluate/build in isolated unprivileged environment without host credentials or writable trusted paths. Verify exact SHA/tree, pin, upstream bytes, actual production derivation and closure NAR identities. Independently compare options, generated units/drop-ins and executable closures, activation scripts, setuid/capabilities, accounts, secret references, firewall, mounts, boot/EFI and recovery state. Dynamic imports, overlays and transitive changes must be covered; unknown semantics deny. Same-host root ownership does not protect against arbitrary candidate root. Remain shadow-only unless effects are bounded; external witness/controller is needed to resist arbitrary candidate root.

Qualification binds baseline/current/booted/selected closure, candidate SHA/tree, inputs, derivation, closure manifest, policy/verifier digest, host fingerprint, boot ID, nonce, timestamps, probe identities/status and artifact digests. Verify signatures against independently pinned keys; anchor journal externally or equivalently. Separate approval from evidence signature. Canonical encoding, key revocation, expiry and replay-resistant nonce consumption under global lock remain implementation obligations. Never record secrets. Recheck ref, all bindings, workload/freeze and recovery immediately before use; ref movement invalidates initial qualification. Future authorization is single use, scoped to host/baseline/closure/policy/action/expiry. Phase 0 issues no token.

## Protected baseline

Preserve modular non-flake NixOS, no Home Manager, generated hardware evidence, stateVersion 26.05. Preserve gen82 permanent profile generation 2, exact closure /nix/store/ln8f9sbkx7hc5wxlbp69waz73173sgfg-nixos-system-helix-26.05.12400.da6dc0e7b260, EFI entry and GC root; retain gen75 and staged gen82 protections. Gen75 contains retired NAS timer and is not equivalent unattended fallback. Helix owns host and local Restic; the NAS-service repository NAS lifecycle/backups, the network-policy repository NAS network/TLS, the key-distribution repository identities, hamSteam library policy, hamCade arcade policy. Do not touch local greeter work. No Phase 0 deployment, reboot, GC, privileged configuration, branch settings or migration.

## Gate sequence

P0 synthetic classifier then independently collected source/effects and signed evidence; owner review trust anchor. P1 separate attended 26.11 migration preserving stateVersion and golden with actual CUDA/emulation closure and hardware tests. P2 one transaction engine with durable fsynced journal, global lock, prior closure pinned before writes and crash reconciliation. P3 independent graded probes. P4 QEMU then attended physical fallback, previous default retained, independent blessing and reset/watchdog for hangs. P5 shadow replay. P6 narrowly approved nonreboot adoption only after recovery proof. Independent encrypted off-NAS recovery remains separate and unqualified.
