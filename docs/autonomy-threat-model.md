# Threat model — Phase 0

| Threat | Control | Residual / proof required |
|---|---|---|
| Agent modifies tests/policy, injects prompt instructions or hooks | Independent pinned harness, deny protected changes, no host execution | Verify collector isolation and credentials |
| GitHub compromise, force push, moving main | Exact SHA/tree approval, protected ref, signed policy | Owner configures rules; verify bypass roles |
| Dirty checkout, symlink or PATH substitution | Detached isolated source, no shared writable paths, trusted executables | Test races and environment injection |
| Candidate root via activation/unit | Pre-root effect analysis; deny unknown and privileged effects | Static diff cannot prove arbitrary code safe; restrict classes or external control |
| Supply-chain/cache/vendor substitution | Pin inputs, verify upstream bytes, derivation and NAR manifests, cache keys | Integrity does not prove benign behaviour |
| Forged/skipped/stale/replayed probe | Independent signature, nonce, exact bindings, mandatory probes, expiry | Trusted time/key custody/anchoring/replay store outstanding |
| Reduced closure or liveness masquerades as readiness | Actual production closure and workload probes | Physical tests outstanding |
| Crash/power loss/boot hang | Durable journal, old default, watchdog, bounded retries | QEMU then physical proof; boot counting alone cannot reset hung host |
| NAS loss/stale backup/retired timer | Local boot independent; deny cross-owner changes | Independent encrypted restore unqualified |
| Governor compromised/unavailable | Fail closed; owner manual path; independent witness | Owner/root compromise outside same-host protection |

## Adversarial programme

P0: malformed/duplicate JSON, unknown effects, stale/missing evidence, moving ref, wrong closure/host/policy, absent user manager, reduced build, modified tests, privileged units, driver/pin, boot entry, backup/firewall/identity, retired timer and golden changes. Synthetic cases are not detection proof.

P2: mock and VM kill before/after every journal transition and profile/EFI mutation, activation/registration/final switch failure, SIGTERM/SIGKILL, power cut, full ESP, concurrent writers, rollback failure and retry exhaustion. Assert previous boot selection, intact roots, no false success, idempotent reconciliation, freeze on ambiguity.

P3: frozen-but-active daemon, absent user manager, broken Plasma, GPU fallback, Vulkan/Proton/Noita failure, missing mount, NAS loss mid-backup with no underlying mount writes, stale restore evidence, DNS loss and active workload. Assert FAIL/UNKNOWN/DEFER.

P4: QEMU then separately authorized physical tests of nonbooting kernel, hang before login, broken session and power cut. Assert automatic return to previous production, permanent golden selectable, no premature blessing and bounded retries.
