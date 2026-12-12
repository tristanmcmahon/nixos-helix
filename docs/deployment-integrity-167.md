# Deployment integrity (GitHub issue #167)

This is the engineering record for issue #167: making the existing attended
deployment path produce trustworthy, machine-verifiable outcomes before PR
#160 (supervised autonomy) progresses beyond policy fixtures. It is a
prerequisite for that work, not an extension of its privileges. Nothing in
this PR merges, deploys, changes the boot default, reboots, or touches the
real ESP/EFI variables/recovery profiles/golden baseline. This document was
substantially revised after an independent review of the first draft
(commit `c295770`) identified remaining gaps against the issue; both rounds
are recorded here rather than silently superseded.

**The acceptance criterion this whole document is written against:** the
deployment command must not knowingly report a stronger outcome than its
evidence supports. Every section below should be read against that bar, not
against "does it usually work."

## Work package A — incident analysis (read before changed, not guessed)

### `scripts/helix-deploy-isolated.sh` — confirmed gaps, now fixed below

Read in full before any change. Confirmed exactly as the issue describes:

- No disk-space preflight anywhere, before build or before activation.
- `rollback_needed` was cleared to `0` on the line immediately after
  `switch-to-configuration switch` returned, with no check in between that
  the switch actually produced a healthy, correctly-selected system.
- The `on_exit` rollback trap issued `nix-env --set` and
  `switch-to-configuration switch` and treated their own exit codes as
  proof of recovery, without independently confirming the restored system's
  identity, health, boot selection or golden recovery readiness.

### `scripts/helix-health.sh` — confirmed as designed, not a defect

`--check` verifies NVIDIA, the games mount, and the configured
`criticalUnits`/`criticalUserUnits` (from `helix.health`, set in
`system/commands.nix`), skipping user-unit checks when
`systemctl --user show-environment` fails. This is intentional, existing
behavior (it separates the runtime gate from recovery readiness per
`docs/survivability-contract.md`) and is unchanged here. Of particular
relevance to the Zokor incident: `helix-ghostty-config.service` and
`helix-git-credential-helper.service` are **not** in `criticalUserUnits`
(see `tests/invariants/core.nix`'s own assertion of that exact list), so
their failure during Zokor was invisible to `helix-health --check`. That gap
is not closed by widening the general-purpose health gate (see Work package
B's "consequential configuration" check below) — deliberately, so the
ordinary runtime gate used elsewhere stays general-purpose rather than
growing a feature-specific unit list.

### The Ghostty configuration writer — confirmed real bug, fixed

`desktop/ghostty.nix`'s `helix-ghostty-config` service ran
`install -m 0644 "$source" "$destination"` directly onto the live
destination path. `install` opens and truncates the destination before
copying; a write failure partway through (confirmed during Zokor's disk
exhaustion: `install: error copying ... No space left on device`) leaves
the destination truncated, which is exactly the observed 0-byte
`config.ghostty`. This is a genuine atomicity defect, not a report of
upstream `install` misbehaving — `install` was never asked to write
somewhere other than the live file.

Fixed in `scripts/helix-ghostty-config.sh` (now a plain file, read into the
service via `writeShellApplication`, like every other Helix command, which
also makes it directly testable — see `scripts/test-helix-ghostty-config.sh`
and Work Package C below): write to a `mktemp`-named file in the same
directory, verify the copy with `cmp`, `chmod`, then `mv` into place, with
explicit cleanup of the temp file on any failed step (a `set -e`-triggered
abort from inside a function does not run a `RETURN` trap — confirmed
directly — so cleanup is explicit, not trap-based). The destination's own
backup copy (`.pre-nixos`) goes through the same atomic helper, closing the
same hazard for that write too. A destination that is unexpectedly a
directory is refused outright rather than silently moved into (which is
what plain `mv` would otherwise do); a destination that is a symlink is
replaced by rename, never followed and written through.

### The git credential helper — investigated, confirmed *not* a bug

`shell/git.nix`'s `helix-git-credential-repair` writes via repeated
`git config --file "$target" --add ...` calls. `git config --file` already
performs its own atomic write (lock file, write, rename) per invocation.
The observed failure during Zokor (`failed to write new configuration file
/home/tristan/.gitconfig.lock`) is that exact safety mechanism correctly
refusing to replace `.gitconfig` under disk exhaustion — not a defect.
Per prior investigation in this engagement, the previously-correct
`.gitconfig` content was never overwritten; there was no regression here.
**No code change was made to `shell/git.nix`.** This is the issue's own
caution made concrete: "Do not assume every symptom shares a proven root
cause" — two failures from the same incident, two different and unrelated
mechanisms, only one of which was an actual bug.

### Steam's crash — not independently reproduced

Steam's SIGSEGV during Zokor is plausibly downstream of the same disk
exhaustion (a common trigger for many unrelated failures at once), but that
correlation was not independently proven in this engagement and is not
claimed as resolved. It remains an open, honestly-reported gap.

### `scripts/helix-update.sh` / `scripts/rebuild.sh` — traced, not changed

Both were read in full. `helix-update.sh` runs the same build/diff/test/
health/register/switch sequence as `helix-deploy-isolated.sh`, with its own
inline rollback (`sudo "$previous/bin/switch-to-configuration" switch` on a
failed health check — note this re-runs `test`, not `switch`, a smaller
pre-existing gap of its own) and no capacity preflight, boot-selection
verification, golden-recovery check or consequential-configuration check
either. This PR deliberately does **not** change `helix-update.sh` or
`rebuild.sh`: issue #167's own evidence section names
`helix-deploy-isolated.sh` specifically, and duplicating all of this
hardening into a second script within this PR would widen it well past
"small, comprehensible changes" for a single engagement.

**This is explicit, tracked follow-up, with a consequence for issue #160:**
`helix-update.sh` and `rebuild.sh` carry the same class of gap as
`helix-deploy-isolated.sh` did before this PR, and have received none of
this hardening. Until they are hardened and qualified to the same bar,
**they must not be added to whatever autonomy execution allow-list issue
#160 defines.** Supervised autonomy over an unqualified deployment path
would defeat the purpose of this entire prerequisite.

## Outcome contract (Work Package A deliverable)

Every `--execute` run of `helix-deploy-isolated.sh` ends in exactly one of
four outcomes, defined in the script's own header comment and enforced by
its control flow, not just documented separately:

| Outcome | Meaning | Who acts next |
| --- | --- | --- |
| `verified_success` | Candidate is running, selected and healthy; the effective boot default independently confirms it with no stale or persistent EFI override; golden recovery readiness is independently confirmed; the Helix-owned generated-configuration writers it depends on actually produced their expected effect. | No one; routine. |
| `rejected_before_mutation` | Stopped by validation (origin, dirty worktree, quick checks, capacity, pre-existing generation mismatch) before any system mutation. | No one; safe to retry. |
| `verified_rollback` | Activation failed or was unhealthy; the previous generation was restored and *independently confirmed* running, selected, healthy, correctly boot-selected and with golden recovery readiness intact. | No one; investigate why the candidate failed, at leisure. |
| `recovery_required` | The outcome is uncertain: rollback could not be fully verified, or mutation began and something failed afterward with rollback no longer appropriate (boot selection, golden recovery, consequential configuration, or a journal that could not be durably written). | The owner, immediately, using the printed exact commands. Never looped or retried automatically. |

`--check` performs no mutation and never touches the journal; only
`--execute` has an outcome to track.

**Whether mutation has begun is tracked by its own variable
(`mutation_began`), independently of `rollback_needed`**, which legitimately
gets cleared once a good switch makes rolling back inappropriate. This is a
structural guarantee, not a remembered special case at each call site: once
`mutation_began=1`, `on_exit`'s own control flow makes
`rejected_before_mutation` unreachable for the rest of that run, by
construction — a later check (boot selection, golden recovery, consequential
configuration) can fail and correctly land on `recovery_required`, without
every call site needing to remember to set that outcome explicitly.

### The deployment journal

A small, private (`0700`), append-only, tab-separated file at
`$HOME/.local/state/helix/isolated-deploy/journal`: one line per recorded
phase (timestamp, commit, candidate closure, previous closure, previous
profile, phase, outcome). It contains store paths and a commit hash — no
secrets, no tokens, no credentials. **A normal `--execute` run writes two
lines, not one:** a non-terminal `switch started` line immediately before
the first mutating activation command, and a terminal `exit <outcome>` line
from `on_exit`.

Its purpose is **discoverability of an interrupted transaction**, not
automation: nothing in this script ever reads the journal to decide what to
do next. The `switch started` line is written and its write is **confirmed
successful before `rollback_needed`/`mutation_began` are armed or any
mutating command runs** — not after — so a failed initial write stops the
run there, with nothing yet mutated and no needless rollback attempted for
a step that never began. Once armed, a run killed outright (`SIGKILL`,
power loss) during or after that point never reaches its own `EXIT` trap —
so that non-terminal line, not a stale success from a previous run, is what
the next invocation finds. The *next* invocation of `--execute` checks the
last line's outcome before doing anything else, and distinguishes several
unsafe conditions rather than only "resolved" vs. "not resolved":

- **Genuinely absent** (no file, or the owner archived it) — safe, treated
  as resolved. This is the *only* condition that counts as "no previous
  transaction": an existing seven-field record with an empty or otherwise
  unrecognised outcome field is explicitly distinguished from this case
  and validated against the finite outcome vocabulary, not passed through
  as raw text — the two can never collide.
- **Unreadable** (permission denied, or the read itself failed) — blocks.
- **Empty** (the file exists but has no content, or its last line is blank)
  — blocks; this could itself be the symptom of a write interrupted at the
  worst possible moment.
- **Malformed** (the last line does not have exactly seven tab-separated
  fields, or its seventh field is empty or not one of the five recognised
  outcome strings) — blocks.
- **A real but non-terminal outcome** (`started`, `recovery_required`) —
  blocks.
- **A real, resolved terminal outcome** (`verified_success`,
  `verified_rollback`, `rejected_before_mutation`) — safe.

Each blocking case prints a tailored message, then the exact commands to
inspect the real system state, then the exact `mv` command to archive the
journal once reviewed. This is deliberately not a flag or a "resume" mode —
acknowledging an interrupted transaction is a manual act, matching
`docs/survivability-contract.md`'s "no autonomous disk, credential or
filesystem changes."

**Write durability and its limits.** `journal_write` `fsync`s the journal
file after every append (`sync -- "$file"`), so a line that matters for
crash discoverability is not left sitting in a page-cache buffer under an
ordinary process kill. **A failed `sync` is propagated as a failed write,
not swallowed**: `journal_write` returns nonzero exactly as it would for a
failed append, since the line is on disk either way but not *confirmed*
durable, and a caller must never treat an outcome that could not be
confirmed durable as if it were. This does **not**, and cannot, guarantee
survival of a genuine physical power loss: storage whose own write cache
lacks power-loss protection can still lose a write after `fsync` returns
success, and a crash in the narrow window between the `printf` and the
`sync` call is not covered either. The `fsync` narrows the exposure; it
does not close it. **A failed terminal journal write is itself treated as
consequential**:
`on_exit` checks `journal_write`'s own exit status, and if it fails (for
example, the exact disk exhaustion this PR hardens against, now striking the
journal itself), the script prints a CRITICAL message naming the outcome it
computed but could not record, and forces its own exit code nonzero — it
never reports success, or exits `0`, on the strength of a write that did not
happen. Rollback (if one was already warranted) is attempted and verified
*before* this check, so a journal failure can never suppress a necessary
rollback or the cleanup that follows it.

**The terminal record's own append can still land even when its `fsync`
fails** — `journal_write` appends first and only then calls `sync`, so a
`verified_success`/`verified_rollback` line can genuinely exist in the file
while its durability is unconfirmed. Left alone, that line would read as a
perfectly resolved terminal outcome to the *next* invocation, silently
defeating the "treat this run as unresolved" promise above even though the
process itself exits nonzero. `on_exit` corrects this with a second,
best-effort append of the same phase, reusing the existing
`recovery_required` outcome rather than introducing a new one — not
depending on its own `fsync` succeeding either, and never looped or
retried — so the file's last line is never a clean terminal outcome whose
durability could not be confirmed. See Work Package C's fifth review round
below for the regression fixture and its own residual limitation (the
corrective append is itself best-effort, not guaranteed).

## Work package B — bounded hardening (what changed and why)

### Capacity preflight, before validation, before build and before activation

`check_capacity`/`preflight_capacity` check available bytes (always) and
inodes (where the filesystem reports them) on `/`, `/nix/store`, `$HOME`,
the actual Nix builder filesystem, and `/boot`. **Identifying each
mountpoint fails closed, not open**: if `mount_target` cannot determine a
path's mountpoint at all (a `df` error, not merely "it matched root"), the
preflight refuses outright rather than silently treating the identification
failure as "shares root's mount, nothing extra to check" — those are
different conditions and were previously conflated for `$HOME` and the
build filesystem (fixed; `/` and `/boot` already failed closed correctly).
`$HOME` and the Nix builder filesystem are *skipped* only once positively
identified as sharing a mountpoint with `/`; `/boot` is held to a stricter
bar still — **it must resolve to a genuinely distinct mountpoint from `/`,
or the preflight refuses outright**, rather than silently measuring root's
free space under the ESP's name because the ESP happened not to be mounted.

The build check targets `/nix/var/nix` (not `${TMPDIR:-/tmp}`, the first
draft's choice): on a daemon-based, multi-user Nix install — the normal
NixOS configuration — a sandboxed build runs under the daemon's own
`build-dir` default, `/nix/var/nix/builds`, which the daemon never inherits
or consults from the calling script's own `TMPDIR`. The first draft was
checking a filesystem the actual builder does not use. `/nix/var/nix`
itself (rather than the `builds/` subdirectory, which may not exist yet) is
checked directly since it is guaranteed to exist and shares the same mount
as wherever a build sandbox would actually be created.

Floors are fixed, conservative numbers, not a figure computed from the
specific build:

- 8 GiB on `/`, `/nix/store` and the build temporary filesystem reuses the
  exact floor `scripts/reinstall/preflight.sh` already treats as unsafe for
  a build, rather than maintaining several different numbers for the same
  judgment.
- 1 GiB on `$HOME` generously covers the home-generated-configuration
  writers Helix owns (Ghostty, git credentials), each a few kilobytes.
- 256 MiB on the ESP covers one more kernel+initrd pair, consistent with
  `configurationLimit = 2` (`system/boot.nix`).
- Inode floors (10,000) are far below a healthy ext4's free-inode count but
  catch real exhaustion. FAT32 (the ESP) reports no inode accounting at
  all; a measured `itotal` of `0` is treated as "not applicable" and
  skipped, never as a failure.

A `df` that cannot be measured (wrong output, missing filesystem) fails
closed — refuses activation — rather than assuming capacity is fine. The
preflight now runs three times: before the (potentially expensive)
validation gate, before the build, and again immediately before activation.
Honestly reported limitation: these are fixed floors reused from existing
project precedent, not dynamically derived from the actual candidate's
closure-size delta; the issue's phrase "measured requirements" is satisfied
only to the extent that the floors are measured *disk state*, not a
per-build requirement computed from the diff.

### Post-switch verification and false-green detection

After `switch-to-configuration switch` returns, the script:

1. Re-reads `/run/current-system` and the selected profile and confirms
   both equal the candidate — catching a `switch` that exits `0` without
   actually landing on the candidate.
2. Re-runs `helix-health --check` against the *now-current* system — a
   "false-green activation" (exit `0`, but the resulting runtime is
   unhealthy) is caught here, independent of `switch-to-configuration`'s
   own exit status.
3. Only once both pass does `rollback_needed` clear (while `mutation_began`
   stays `1` for the rest of the run). Rollback protection stays active
   through the entire window above; a failure at either step rolls back,
   verified (see below).

### Boot selection: three independent checks, never auto-corrected

`check_boot_selection` is the direct response to item 1 of the follow-up
review, and reproduces the actual generation-84 incident rather than a
simplified stand-in:

1. **loader.conf's own declared default, read directly.** `sudo cat
   /boot/loader/loader.conf` and its named entry
   (`/boot/loader/entries/<id>.conf`) are read without going through
   `bootctl`'s own interpretation. Checking the entry's `init=` alone is
   **not enough**: the actual generation-84 incident was production and a
   named candidate profile referencing the *identical* closure, where
   loader.conf resolved to the named profile's own bracketed title
   (`NixOS [helix-candidate-2611]`), not production's plain `NixOS` entry,
   even though both entries' `init=` pointed at the same closure. The
   check reads the entry's `title` as well as its `options`, and treats a
   bracketed title as the documented collision regardless of whether the
   closure happens to match — reproduced exactly in
   `scripts/test-helix-deploy-safety.sh`.
2. **The EFI-effective default, independent of loader.conf — compared by
   entry identity, not merely by closure.** `sudo bootctl status`'s
   "Default Boot Loader Entry" stanza is parsed separately; its `source:`
   field's filename (the effective entry's own ID) is compared directly
   against loader.conf's own `default_id` from step 1. Comparing `init=`
   alone (the first draft's approach) is **not enough**, for exactly the
   same reason step 1 cannot stop at `init=`: two different entries can
   share a closure, so an EFI override that silently re-points the
   firmware at a *different* entry sharing the candidate's own closure
   would pass an `init=`-only check while still being the exact documented
   hazard. Comparing entry IDs cannot be fooled by that shape.
3. **Whether a persistent *or* one-shot override exists at all, even one
   that currently resolves correctly.** The authoritative signal is
   `efivarfs` itself — both `LoaderEntryDefault-*` (persistent) and
   `LoaderEntryOneShot-*` (consumed by firmware after the next boot, but
   still a sign the *next* physical boot may not follow loader.conf
   either) — not an inference from `bootctl`'s prose. Per `loader.conf(5)`,
   the persistent variant "does not expire" and silently outlives this
   deployment, exactly as documented in `docs/boot-menu.md`'s own account
   of the Zokor incident — so it is flagged even when it is not currently
   causing any visible problem, because claiming full success while a
   known, documented hazard remains outstanding would overstate the
   evidence. **Inspection failure itself fails closed**: a nonzero `find`
   (efivarfs genuinely could not be inspected) is distinguished from a
   zero-exit, empty-output `find` (inspected, confirmed absent) and is
   never treated as the latter — the first draft's `|| true` conflated the
   two, silently treating "could not check" as "confirmed clean."

All three failure modes print the exact attended `bootctl` commands and
**never modify an EFI variable themselves** — the attended-only correction
policy from the original issue is retained exactly. This check is
non-rollback-triggering in the success path (see "a judgment call," below)
but **is** part of rollback verification (see next section) — a failure
here, in either path, yields `recovery_required`/an unverified rollback,
never a silent pass.

Honest note on interpretation, carried over from the first draft: the
issue's wording for the success path ("keep rollback protection active
until final post-switch verification: ... effective boot default ... as a
separate attended deployment check") admits a reading where the boot
default also gates rollback there. This PR keeps the non-rollback-triggering
design for the *success* path specifically: by the time it runs, the running
system is already confirmed correct and healthy, and `docs/boot-menu.md`'s
own prior investigation establishes that the fix for a stale default is
always `bootctl set-default`, never a system rollback — rolling back a
healthy candidate would not fix an unrelated EFI variable. For *rollback*
verification, the review's instruction is unambiguous ("verify effective
boot selection as well as running/selected identity and runtime health"),
and this PR implements that directly: an unverifiable boot default after a
restore now produces `recovery_required`, not a false `verified_rollback`.

### Golden recovery readiness: a deployment-acceptance check, not a runtime one

`check_golden_recovery` runs
`helix-golden-recovery-status --verify-boot-entry` (already a separate,
read-only, privileged reporting tool — see `system/golden-recovery.nix`'s
own comment: "deliberately not part of `helix-health --check`") against the
candidate (success path) or the restored previous generation (rollback
path). This is new in this PR and answers the review directly:
golden being degraded does not mean the candidate or restored system is
itself unhealthy, so it stays out of the NAS-independent runtime gate,
exactly as `docs/survivability-contract.md`'s recovery-readiness plane
requires — but it **is** now a deployment-acceptance requirement: a
degraded golden baseline can no longer be silently carried forward as part
of an otherwise "successful" deployment or a "verified" rollback.

### Consequential configuration: the actual effect, not just a unit result

`check_consequential_configuration` is the direct response to item 4. It
checks, for `helix-ghostty-config.service` and
`helix-git-credential-helper.service`:

- The unit's own recorded `systemctl ... show -p Result` (the correct
  signal for a `Type=oneshot` unit, whose `is-active` state is `inactive`
  after a successful run, not `active` — using `is-active` here would be a
  silent false negative).
- The **actual file the writer was supposed to produce**, compared against
  its generated source with `cmp`. This is the stronger of the two checks:
  a unit can report success while the deployed content does not actually
  match if something unexpected intervenes, and a writer that fails while
  *preserving an older valid file* (exactly what the Ghostty atomic-write
  fix now guarantees never silently corrupts) must still be caught here,
  because the old content no longer matches the new generated source. This
  is exercised directly in `scripts/test-helix-deploy-safety.sh`: a
  "successful" unit result with stale deployed content still fails the
  check.

This check is deliberately **not** folded into `helix-health.sh`'s
`criticalUserUnits`: the ordinary runtime gate stays general-purpose and
feature-agnostic (any feature's health already drops out when its module is
disabled, per that file's own comment), rather than growing a hardcoded list
of deployment-specific writer units. It is gracefully skipped (not failed)
when no user session is available, mirroring `helix-health.sh`'s own
`systemctl --user show-environment` fallback.

### Verified rollback

`verified_rollback_restore` issues the restore commands step by step, and
**independently confirms each step** rather than trusting its exit code:
the profile set, the switch, then re-reading both `/run/current-system`
*and* `/nix/var/nix/profiles/system` against the protected previous
closure, then that generation's own `helix-health --check`, then
`check_boot_selection`, `check_golden_recovery` and (new in this revision)
`check_consequential_configuration` against the restored previous
generation — the same full acceptance bar a fresh deployment is held to,
not a reduced one. Only once all of these pass is the outcome
`verified_rollback`. Each failure mode prints its own specific attended
recovery commands rather than one generic message. An expired `sudo -n`
credential fails immediately (never prompts) and is caught by the first
step. **Any unverified recovery condition — including boot selection,
golden recovery or consequential configuration, not only identity and
health — yields `recovery_required`**, with no retry loop, no broadened
privilege, no autonomous reboot.

### Testability refactor

All of the above is implemented as pure, parameterised functions
(`check_capacity`, `preflight_capacity`, `check_boot_selection`,
`check_golden_recovery`, `check_consequential_configuration`,
`journal_write`, `journal_last_outcome`, `journal_is_resolved`,
`verified_rollback_restore`) defined before `main()`. The script's
imperative body (argument parsing, the real origin allow-list check, the
real fetch, build and activation) lives inside `main()`, called only when
the file is executed directly (`[[ ${BASH_SOURCE[0]} == "$0" ]]`), not when
sourced. This lets `scripts/test-helix-deploy-safety.sh` source the real
file and call the real functions with mocked `df`/`sudo`/`bootctl`/
`systemctl`/`cmp` on `PATH`, without needing a real git remote, a real
build, or real `sudo`. `scripts/test-helix-deploy-integration.sh`, new in
this revision, goes further and drives `main()` itself — see Work Package
C.

## Work package C — adversarial qualification

### Unit-level fixtures (`scripts/test-helix-deploy-safety.sh`)

| Scenario | Mechanism |
| --- | --- |
| Low bytes/inodes before validation, build or activation | Mocked `df` |
| The ESP reports no inode accounting (FAT32) | Mocked `df` reporting `itotal=0` |
| The ESP is not an independently mounted filesystem | Mocked `df --output=target` reporting the same target as `/` |
| `$HOME`/the Nix builder filesystem are checked when distinct from `/`, and fail closed (not open) when their mount identity itself cannot be determined | Mocked `df` |
| Unmeasurable mount identity or capacity (fails closed) | Mocked `df` exiting nonzero |
| Boot default matches the candidate, by entry identity | Mocked `sudo cat`/`bootctl`/`find` |
| The actual generation-84 same-closure, bracketed-title collision | Mocked `sudo cat` returning a bracketed named-profile title with a *matching* `init=` |
| A genuinely different closure selected (the simpler collision variant) | Mocked `sudo cat` returning a mismatched `init=` |
| Stale EFI override by entry identity (loader.conf and the effective `source:` disagree, even with no claim their closures differ) | Mocked `sudo cat`/`bootctl` |
| Persistent EFI override present but currently correct | Mocked `sudo find` returning a `LoaderEntryDefault-*` path |
| One-shot EFI override present, checked independently of the persistent one | Mocked `sudo find` returning a `LoaderEntryOneShot-*` path |
| A failed efivarfs inspection (nonzero `find`) fails closed, never treated as "confirmed no override" | Mocked `sudo find` exiting nonzero |
| `bootctl`/loader.conf unavailable | Mocked `sudo` exiting nonzero |
| Golden recovery pass/fail/missing tool | Stub `helix-golden-recovery-status` |
| Consequential configuration: unit success+content match, no user session, unit failure, unit success+stale content, credential helper mismatch | Mocked `systemctl`, real disposable files, mocked `cmp` |
| Verified rollback (clean, including boot selection, golden recovery and consequential configuration) | Mocked `sudo`/`systemctl`/`cmp`/`git`, stub `switch-to-configuration`/`helix-health`/`helix-golden-recovery-status` |
| Rollback's own `switch-to-configuration` fails; expired sudo credential; identity/health fine but boot selection is not | Stub exit codes |
| Journal: absent, non-terminal, unreadable, empty, malformed (including a well-formed line with an empty or garbage outcome field, distinct from genuine absence), a durability (`sync`) failure distinct from an append failure; write failure to a nonexistent directory | Direct journal-file manipulation, mocked `sync` |
| Structural guard: the `switch started` journal line precedes the first mutating command; `mutation_began` is set once and never cleared | Source inspection of the real file (a narrow, explicit exception to "not source-grep assertions" — used only to pin an ordering invariant, never as a substitute for the integration fixtures below) |
| Zero-byte/partial writer output never corrupts the live file; symlink destinations are replaced, not followed; directory destinations are refused; orphaned temp files are cleaned up | `scripts/test-helix-ghostty-config.sh`, mocked `cp` |
| Origin allow-list refusal before any fetch/worktree/sudo | `scripts/test-helix-deploy-isolated.sh` (pre-existing, unchanged) |
| Real package builds (catches Nix-level packaging mistakes) | `tests/isolated-deploy-package.nix`, `tests/ghostty-config-package.nix` |

### Integration fixtures (`scripts/test-helix-deploy-integration.sh`)

The review's strongest correction: unit fixtures exercise helper functions
in isolation, not `main()`'s real control flow and real `EXIT`/`INT`/`TERM`
traps. This new fixture drives the actual script, as a real subprocess,
inside a fully isolated, mocked environment:

- **The origin allow-list is never touched or weakened.** Every fixture
  checkout really has `origin=https://github.com/tristanmcmahon/nixos-helix.git`,
  exactly as the allow-list requires. The fetch itself is redirected to a
  disposable local bare repository using git's own `url.<base>.insteadOf`
  mechanism (a standard git feature, configured only in a scratch, isolated
  `HOME`'s `.gitconfig` — the production script has no awareness this
  redirection exists). `git remote get-url` deliberately *expands*
  `insteadOf` when displaying a URL (documented in `git-remote(1)`), which
  would otherwise leak the redirect into the exact string the allow-list
  compares against; a narrow wrapper intercepts only that one subcommand
  (rewriting it to the equivalent `config --get`, which does not expand),
  leaving every other git operation, including the real fetch, untouched.
- `sudo`, `nix-build`, `nvd`, `systemctl`, `cmp` and `df` are mocked on
  `PATH`; `/run/current-system` / `/nix/var/nix/profiles/system` identity
  is mocked via `readlink` (the script only ever resolves these paths and
  passes the result elsewhere — it never writes to them directly). No real
  root, build, ESP or EFI variable is used or required anywhere.
- `/etc/helix/ghostty/config.ghostty` is the one real, root-owned absolute
  path `check_consequential_configuration` reads by default on an actual
  Helix host — not something a non-root test can write, and not a reason to
  add a test-only override to the production script. `bwrap` (already this
  project's established technique for exercising real absolute paths
  without root or real mutation — see the 26.11 bootloader builder
  qualification) binds fixture content over just that one path; everything
  else is a real, read-only view of the host, with the fixture's own
  scratch directory re-exposed read-write on top of it. `shell.nix` now
  includes `bubblewrap` for this.

Scenarios covered, each asserting command ordering (via line-position in
the captured transcript), observed effects (journal content, which system
is "running"/"selected" afterward), exit codes and recorded outcomes:

| Scenario | What it proves |
| --- | --- |
| Successful deployment | Full build→activate→verify sequence in the right order; exactly two journal lines; `verified_success` |
| Capacity gate before validation | Refuses before any fetch; `rejected_before_mutation` |
| Capacity gate immediately before activation | Refuses after the build but before test-activation; `rejected_before_mutation` |
| Failed test activation | Triggers verified rollback; running system restored |
| Failed registration | Triggers verified rollback after test-activation already passed |
| False-green final switch | `switch-to-configuration` exits `0` without actually moving selection; caught by the post-switch identity check, not trusted from the exit code; verified rollback |
| Configuration output failure | `recovery_required`, not a rollback — the running system is otherwise fine |
| Stale EFI override | `recovery_required`, not a rollback |
| The actual generation-84 same-closure collision | `recovery_required`, not a silent pass |
| Failed rollback verification | `recovery_required`, with the exact attended commands, after both the candidate and the rollback itself fail |
| Rollback restores identity/health/boot selection/golden cleanly, but consequential configuration cannot be confirmed afterward | `recovery_required`, not a false `verified_rollback` — exercises `verified_rollback_restore`'s new `check_consequential_configuration` call end to end |
| Journal write failure (the whole write fails, append included) | Forces a nonzero exit and the CRITICAL message even though the deployment itself would otherwise have succeeded; the journal's last line stays `started`, never gains a false terminal line |
| Terminal journal append succeeds but its own `fsync` fails | Forces a nonzero exit; the journal's last line is the corrective `recovery_required`, never a false `verified_success`; the *next* invocation refuses to proceed before any fetch; a subsequent normal run (after archiving) still succeeds |
| Malformed journal | Blocks the next run before any fetch |
| Interrupted transaction discovery | A real `SIGKILL` (inside an isolated PID namespace, so the signal reliably reaches the whole sandboxed process tree) leaves `started` as the journal's last line; the next invocation refuses to start; archiving the journal and retrying then succeeds normally |

All of the above (unit and integration) run as part of
`scripts/check.sh --quick` (added to `scripts/checks/static.sh`'s fixture
list) and therefore on every push/PR via `.github/workflows/ci.yml`, plus
their own targeted, path-filtered workflows (`isolated-deploy-check.yml`,
extended; `ghostty-config-check.yml`) that additionally build the real
installed commands.

**What these fixtures do not and cannot prove:** a mocked command returning
nonzero, a manually truncated journal, or even a real `SIGKILL` of the test
subprocess is not proof of behavior under a real power loss at an arbitrary
hardware instruction boundary. These are three different things, kept
distinct on purpose:

- **Catchable interruption** (`Ctrl-C`/`SIGINT`) still runs the `EXIT` trap
  normally (`trap 'exit 130' INT` calls `exit`, which always runs the
  `EXIT` trap) — it is *not* a test of the interrupted-transaction
  discovery mechanism at all, since a terminal journal line still gets
  written. An earlier draft of this document incorrectly suggested using
  `Ctrl-C` for that purpose; corrected below.
- **Uncatchable termination** (`SIGKILL`, what the integration fixture
  actually exercises) genuinely bypasses the `EXIT` trap and is the right
  tool for testing discovery of a non-terminal journal line.
- **Real physical power loss** is neither of the above: it can also lose
  writes that already returned success from `fsync`, depending on the
  storage's own write-cache behavior. Nothing in this engagement claims to
  have tested this, and nothing short of an actual, attended power-loss
  drill on real hardware could.

## Self-review (adversarial, before handoff)

### First round (before the follow-up review)

A high-effort adversarial review of the first draft found and fixed, in
order of severity: the journal not writing a non-terminal entry before
mutation began (fixed by the `switch started` line, now guarded by a
structural test); `verified_rollback_restore` checking only
`/run/current-system`, not the selected profile (fixed to check both, with
per-step diagnostics); `on_exit`'s own journal write being unguarded under
`set -e` (fixed, later superseded by the stronger handling described
above); the two CI workflows invoking non-executable test scripts with `./`
instead of `bash` (fixed); the Ghostty writer's backup copy still being
non-atomic two lines below the fix for the same hazard (fixed). One claim
(a glob-metacharacter concern in a `[[ ]]` pattern match) was checked
directly and dismissed — bash's documented behavior already makes the
quoted portion literal.

### Second round (implementing this follow-up review)

Building the integration fixture surfaced three additional, real bugs,
caught by running the real script rather than its helper functions in
isolation:

- An early `readlink` mock's fallback branch called `command readlink
  "$@"` to reach the real tool — but `command` only bypasses shell
  functions/aliases, not another external file of the same name earlier on
  `PATH`, so it called itself, forever (`bash: warning: shell level (1000)
  too high` was the symptom). Fixed by capturing the real tool's absolute
  path before the mock directory was added to `PATH`, exactly as the `git`
  and `cmp` mocks already did correctly.
- The real `nix-output-monitor`, if present on the ambient `PATH`, expects
  `nix-build`'s actual JSON progress protocol on stdin; feeding it this
  fixture's plain mock output produced the same runaway symptom. Mocked
  `nom` as a plain passthrough.
- A single `nix-env` mock control file affected both the registration call
  (targeting the candidate) and the rollback's own profile-restore call
  (targeting the previous profile), so a fixture meant to fail only
  registration also made its own rollback fail. Made the control file
  path-specific.
- Backgrounding `run_deploy` (for the journal-write-failure and
  interrupted-transaction fixtures) runs the function in a subshell; its
  internal `code=`/`out=` assignments never reach the parent shell, and the
  function's own final command (`set -e`) always exits `0`, so `wait`
  could not recover the real exit status. Fixed with an explicit
  `return "$code"` and by computing `out` in the parent before
  backgrounding.
- `kill -KILL` on the backgrounded subshell did not reliably terminate the
  `bwrap`-sandboxed process tree beneath it (no PID namespace meant the
  kernel had no "kill everyone in this namespace" trigger). Fixed by adding
  `--unshare-pid` to the sandbox.

Also corrected directly from the review's own list, beyond new code:
`check_boot_selection` (renamed from `check_effective_default`) now checks
the boot entry's `title` as well as its `init=`, specifically to catch the
same-closure/bracketed-title collision that an `init=`-only check would
silently pass (see Work Package B); the runbook below was restructured for
the catchable/uncatchable/power-loss distinction and the journal-line-count
correction, and the risky exercises it previously bundled in are now a
separate, explicitly owner-approved section.

Not fixed, left as nits: `check_capacity`'s three `df`-field-measurement
blocks (avail/itotal/iavail) repeat the same parse-and-validate shape; a
shared helper would be marginally shorter but was judged not worth the
churn. `check_boot_selection` parsing `bootctl status` prose instead of
structured (`--json`) output remains a deliberate choice to avoid adding a
`jq` runtime dependency; it is an acknowledged, documented limitation (see
below), not a new finding.

### Third round (independent review of the completed follow-up)

A fresh independent review of the finished diff, run after the integration
fixture was already green, found one real bug class across three call
sites, all genuine but caught before this document's own verification
claims were finalised:

- `preflight_capacity`'s four `mount_target` calls
  (`root_target=$(mount_target /)`, and the equivalent for `$HOME`, the
  build-tmp filesystem and `/boot`) and the post-switch
  `current=$(readlink -e /run/current-system)` /
  `selected=$(readlink -e ...)` pair were unguarded command substitutions.
  Under `set -e`, a failing substitution in a bare assignment statement
  aborts immediately, before the function's own crafted diagnostic
  (`'Refusing activation: could not determine the mount identity...'`,
  `'CRITICAL: switch-to-configuration reported success but...'`) ever
  prints — confirmed by direct reproduction in a clean subshell. **The
  existing unit fixture for this exact scenario did not catch it**,
  because it called `preflight_capacity` as the condition of an `if`
  statement (via the shared `expect_fail` helper) — and bash exempts a
  function's *entire* body from `set -e` for as long as that function is
  itself being used as an `if`/`while`/`until` condition, confirmed
  directly with a minimal repro. Production's own `main()` calls
  `preflight_capacity` as a bare statement, with no such exemption, so the
  fixture had been passing for the wrong reason. Fixed by guarding all four
  `mount_target` calls and both `readlink` calls with `|| true`, matching
  the pattern `check_capacity` already used correctly elsewhere in this
  same file, and by adding a dedicated regression fixture that invokes
  `preflight_capacity` **bare, in a real subprocess** rather than through
  `if` — confirmed to actually catch the bug by deliberately reverting the
  fix and watching the new fixture fail, then restoring it.
- `on_exit`'s scratch-directory cleanup (`rm -f -- "$scratch/system"`) was
  also unguarded; a failing `rm` inside the `EXIT` trap itself would abort
  `on_exit` before its own final `exit "$code"`, silently replacing the
  deployment's carefully computed outcome code with whatever `rm` happened
  to return. This specific line predates this PR, but now sits inside the
  heavily rewritten `on_exit` whose entire purpose is reliably classifying
  and reporting the outcome, so it was fixed here rather than left as
  someone else's problem. Guarded with `|| true`, consistent with the
  adjacent `rmdir` line, which was already guarded this way.

This round is a useful, concrete illustration of the acceptance bar this
whole document opens with: the bug was never about the *feature* (capacity
and identity checks) being wrong, only about whether a failure inside them
could silently discard the diagnostic they existed to produce — exactly the
gap between "usually works" and "cannot overstate its own evidence."

### Fourth round (independent review restricted to six concrete defects)

A further independent review, deliberately scoped to concrete defects in
the existing contract rather than new architecture, found six real issues,
all fixed:

- `journal_write`'s `sync -- "$file" 2>/dev/null || true` swallowed a
  durability failure outright. Fixed to `sync -- "$file" || return 1`, so a
  failed `fsync` is propagated exactly like a failed append — a durability
  operation failing can no longer leave an outcome silently accepted as
  verified.
- `journal_last_outcome` returned a seven-field line's raw seventh field
  unvalidated. A line with an *empty* seventh field collided with the
  bare-empty-string sentinel used for "genuinely absent" journal, meaning a
  malformed record could be silently treated as if no previous transaction
  had ever run. Fixed by validating the field against the five-member
  finite outcome vocabulary explicitly (`started`, `verified_success`,
  `verified_rollback`, `rejected_before_mutation`, `recovery_required`),
  returning `malformed` for anything else, including empty and
  unrecognised-but-nonempty text.
- The `switch started` journal write happened *after* `rollback_needed`/
  `mutation_began` were already set to `1`. A failed initial write would
  still leave rollback armed for an activation that had not actually
  begun, needlessly attempting to roll back an untouched system. Fixed by
  confirming the write succeeds first, and arming rollback/mutation
  tracking only afterward; a failed initial write now stops with
  `rejected_before_mutation` and no rollback attempt.
- `check_boot_selection`'s efivarfs inspection (`|| true` on a failing
  `find`) silently treated an inspection *failure* the same as a confirmed
  absence, and checked only the persistent override, never the one-shot
  variant. Fixed to capture `find`'s real exit status and fail closed on a
  nonzero one, and to check `LoaderEntryOneShot-*` independently of
  `LoaderEntryDefault-*`. Separately, the EFI-effective comparison itself
  was still `init=`-based, which (as the generation-84 collision already
  established for loader.conf) cannot distinguish two different entries
  sharing one closure — fixed to compare the effective entry's own ID
  (`source:`'s filename) against loader.conf's declared default by
  identity.
- `preflight_capacity`'s `$HOME` and build-filesystem checks were fail
  *open*: `[[ -n $home_target && $home_target != "$root_target" ]]`
  silently skipped the dedicated check whenever `mount_target` failed to
  identify the mountpoint at all (empty string), exactly the same as when
  it was identified as sharing root's mount — two different conditions
  collapsed into one. Fixed to fail closed on an unidentifiable mount,
  matching `/` and `/boot`'s existing (correct) behavior. Separately, the
  build check targeted `${TMPDIR:-/tmp}`, which a daemon-mediated sandboxed
  build never actually uses — fixed to check `/nix/var/nix`, the real
  builder's own filesystem on a standard multi-user NixOS install.
- `verified_rollback_restore` verified identity, health, boot selection and
  golden recovery, but not consequential configuration — meaning a
  rollback could be reported `verified_rollback` while a stale
  Ghostty/credential-helper writer result went unchecked, a smaller
  version of the same gap the success path already closed. Fixed by
  adding the same `check_consequential_configuration` call used in the
  success path.

Building the new regression fixtures for these surfaced two further,
independent bugs, caught the same way the integration harness's own bugs
were in the third round — by actually running the code rather than
reasoning about it:

- A unit fixture for the `sync`-failure case above initially failed to
  catch anything: `sync` had already been resolved once earlier in the
  same test script (via an earlier, unmocked `journal_write` call), and
  bash's command hash table does not re-search `PATH` for a name it has
  already resolved, even once a higher-priority mock later appears —
  confirmed directly. The shared `mock`/`reset_mocks` helpers now call
  `hash -r` after creating or clearing mocks, closing this for every
  mocked command in the file, not only `sync`.
- The existing collision/stale-override unit fixtures still encoded the
  *previous* `init=`-based comparison shape (a single shared `bootctl`
  mock line per scenario); updating them to the ID-based comparison also
  required separating the mocked loader.conf entry's own content from the
  mocked `bootctl status` "Default Boot Loader Entry" source, since the
  two are no longer expected to be read the same way.

Every one of the six fixtures above was confirmed, individually, by
reverting its corresponding production fix, watching the fixture fail,
then restoring the fix and watching it pass again — the same discipline
used in the third round, applied to all six this time rather than a
subset. Two of those revert passes caught additional problems with the
*fixture itself*, not the production code, before landing on a fixture
that actually isolates the claimed defect:

- The initial `$HOME`-mount-identity-failure fixture passed even against
  the deliberately reverted (buggy) production code, because its mock
  made `/boot` *and* the Nix builder filesystem fail identification too —
  the still-correct, unreverted fail-closed checks for those two paths
  caught the overall run first, for the wrong reason, masking whether the
  `$HOME`-specific revert was ever actually exercised. Fixed by making the
  mock resolve every path except `$HOME` successfully, isolating the one
  condition this fixture claims to test.
- The consequential-configuration-in-rollback defect was only caught by
  the integration fixture at first; the corresponding unit fixture in
  `scripts/test-helix-deploy-safety.sh` did not exist yet. Added a direct
  unit-level case (mirroring the existing boot-selection-fails-during-
  rollback case) rather than relying on the slower integration path alone
  to catch a regression here.

### Fifth round (final targeted correction: terminal durability semantics)

A final, deliberately narrow review found one more real defect in exactly
the mechanism the fourth round had just hardened: `journal_write` appends
the terminal line *before* calling `sync`, so if the append succeeds but
the subsequent `fsync` fails, a `verified_success`/`verified_rollback` line
genuinely exists in the file. The fourth round's fix made `on_exit` report
this as a failure (nonzero exit, a CRITICAL message) but never corrected
the *file itself* — the next invocation's `journal_is_resolved` check would
read that already-written, well-formed terminal line and treat the
transaction as cleanly resolved, silently contradicting the CRITICAL
message's own "treat this run as unresolved" promise.

Fixed with the smallest change consistent with the existing architecture:
`on_exit`, on a `journal_write` failure for the terminal record, makes one
further best-effort append of the *same* record with its outcome field
overwritten to `recovery_required` — an outcome already in the five-member
vocabulary, not a new one — and does not depend on this second append's own
`fsync` succeeding, nor retry it. This is deliberately scoped to the
terminal ("exit") write only; the pre-mutation "started" write already
exits before any mutation occurs on its own failure (per the third round)
and needed no change.

Verified directly: the new integration fixture was confirmed to fail
against the unfixed code (reverting the corrective append and re-running
reproduced exactly `journal's last line looks like a clean, resolved
outcome despite the unconfirmed terminal sync`), then to pass once restored.
It also demonstrates, in the same scenario, that: the deployment itself
still exits nonzero; the *next* invocation refuses to proceed before any
fetch; and a subsequent normal run (after the owner archives the
unresolved journal) still succeeds cleanly — the fix only engages for a
genuine durability failure, not every run.

**Residual limitation, stated plainly**: the corrective second append is
itself best-effort and uses the same underlying storage that just failed
to confirm durability for the first append. In the narrow case where even
this second append cannot land at all (not merely fail to `fsync`, but
fail to write anything), the original terminal line would remain
uncorrected. This is not fixed, and is not claimed to be fixed — it is the
same class of residual exposure already acknowledged for `fsync` itself:
software on top of a sufficiently failed storage layer cannot manufacture
a guarantee the hardware will not give it. The window this closes is the
common case (append succeeds, `fsync` specifically fails); it does not
claim to close every case.

## Residual limitations, reported honestly

- `helix-update.sh`/`rebuild.sh` carry the same class of gap and were not
  hardened in this PR — explicit follow-up scope, and (see Work Package A)
  a hard blocker for including them in any future autonomy allow-list under
  issue #160 until they are.
- Capacity floors are fixed and reused from existing precedent, not
  computed from the specific candidate's closure-size delta.
- `check_boot_selection`'s parsing of `loader.conf`/`bootctl status` text
  is based on the format already documented and used in
  `docs/boot-menu.md`, but has only been exercised against mocked output in
  this engagement, not the real commands on Helix — physical qualification
  below must confirm the real field layout matches.
- The boot-selection check's non-rollback-triggering design *for the
  success path* is a judgment call on ambiguous wording in the issue; see
  Work Package B. Rollback verification itself now unambiguously includes
  boot selection and golden recovery, per the follow-up review.
- Steam's SIGSEGV during Zokor remains unreproduced; its relationship to
  the disk exhaustion is plausible, not proven.
- The journal, even with its added durability and validity checks, proves
  a transaction is discoverable; it cannot prove anything about system
  state at the exact moment of a real, physical power loss — see the
  catchable/uncatchable/power-loss distinction above.
- The integration fixture's `bwrap`/PID-namespace/background-process
  machinery is itself nontrivial; it was validated by deliberately
  reproducing and fixing three real bugs during its own construction (see
  Self-review, second round), but it is new infrastructure in this PR, not
  a long-proven one.

## Attended physical qualification runbook (owner-only; not performed here)

Nothing in this engagement activates, reboots, or touches the real ESP/EFI
variables. The following must be performed on Helix itself, attended, once
this PR is reviewed and **merged** — this is the acceptance milestone the
issue distinguishes from implementation. Run the automated gates first,
exactly as this PR's own verification did:

```bash
./scripts/dev-shell.sh --run './scripts/check.sh'         # quick gate, includes both fixture suites above
./scripts/dev-shell.sh --run './scripts/check.sh --full'  # release gate, builds the system closure
./scripts/dev-shell.sh --run 'nix-build --no-out-link tests/isolated-deploy-package.nix'
./scripts/dev-shell.sh --run 'nix-build --no-out-link tests/ghostty-config-package.nix'
```

### Part 1 — ordinary attended qualification

1. **Confirm starting state.**
   ```bash
   readlink -e /run/current-system /nix/var/nix/profiles/system
   helix-health --check
   df -h / /nix/store /boot
   ```
2. **Bootstrap the actual reviewed script — not whatever is currently
   installed.** The installed `helix-deploy-isolated` reflects whatever
   commit was last activated on the system, not this PR's own changes,
   until a full `nixos-rebuild switch` has picked them up — which has not
   happened and is not authorised by this issue. Fetch this reviewed
   branch into a disposable worktree purely to obtain the reviewed script
   *file*, and run that file directly with `bash`. It still operates on
   the real, canonical checkout (`$HOME/Projects/nixos-helix` by default,
   via `helix_checkout`) for its own git fetch, worktree and journal
   state — only the script file being executed comes from the reviewed
   branch; everything it fetches and would activate is still reviewed
   `main`, exactly as the installed command would, which is the point:
   this qualifies the *script's own new behavior* (capacity, boot
   selection, journal semantics), not an unmerged deployment.
   ```bash
   git -C "$HOME/Projects/nixos-helix" fetch origin deployment-integrity-167
   git -C "$HOME/Projects/nixos-helix" worktree add /tmp/deployment-integrity-167-review \
     origin/deployment-integrity-167
   review=/tmp/deployment-integrity-167-review/scripts/helix-deploy-isolated.sh
   ```
   Remove the scratch worktree once qualification is complete:
   `git -C "$HOME/Projects/nixos-helix" worktree remove /tmp/deployment-integrity-167-review`.
3. **Dry-run the new gate with `--check`** (no activation, confirms the
   quick validation path and that the journal is untouched):
   ```bash
   bash "$review" --check
   ls -la "$HOME/.local/state/helix/isolated-deploy/journal" 2>&1 || true
   ```
4. **Run a real `--execute`** using the same bootstrapped script:
   ```bash
   bash "$review" --execute
   ```
   Confirm the capacity preflight messages appear **twice** (before
   validation and immediately before activation — there is no separate
   "before build" message; the validation-time check already covers that
   window), and confirm the run ends with "Successful isolated deployment"
   or a clearly printed `recovery_required`/rollback with exact next steps
   — never a silent, ambiguous exit.
5. **Inspect the journal and confirm the record count.** A single
   `--execute` run writes exactly **two** lines, not one: the pre-mutation
   `started` line, then the terminal outcome line.
   ```bash
   tail -n2 "$HOME/.local/state/helix/isolated-deploy/journal"
   ```
6. **Confirm the effective boot default independently**, matching what the
   script itself checked, and capture the *complete* stanza rather than a
   fixed line count that might truncate it:
   ```bash
   sudo bootctl status | sed -n '/Default Boot Loader Entry:/,/^$/p'
   sudo cat /boot/loader/loader.conf
   ls /sys/firmware/efi/efivars/ | grep LoaderEntryDefault || echo 'no persistent override'
   ```
7. **Confirm golden recovery readiness independently:**
   ```bash
   sudo helix-golden-recovery-status --verify-boot-entry
   ```
8. **Confirm Ghostty's writer behaves identically on the real host** after
   a normal login (no special action needed — it is a `oneshot` user
   service):
   ```bash
   systemctl --user show -p Result --value helix-ghostty-config.service
   cmp /etc/helix/ghostty/config.ghostty ~/.config/ghostty/config.ghostty
   ```

### Part 2 — the interrupted-transaction mechanism: already safely proven, not a routine production exercise

Exercising genuine discovery needs an **uncatchable** termination, not
`Ctrl-C` (which still runs the `EXIT` trap normally and writes a terminal
journal line — it does not test this mechanism at all, despite an earlier
draft of this document suggesting otherwise). `scripts/test-helix-deploy-
integration.sh`'s "interrupted transaction discovery" scenario already
proves this mechanism with a real `SIGKILL`, safely, inside a disposable
`bwrap` sandbox with every privileged command mocked — that is what
qualifies the *logic*, and it already ran as part of the automated gates
above. Repeating it against a real, unsandboxed invocation on production
is a different, materially riskier exercise: it still runs a real,
privileged `sudo switch-to-configuration test` against the live system
before being killed. That belongs in Part 3 below, under its own explicit
go-ahead, not here as routine qualification.

Either way, this proves discovery of an uncatchable termination; it does
not, and cannot, prove behavior under a real physical power loss (see the
residual limitations above) — no step in this runbook claims to.

### Part 3 — risky exercises: a separate, explicitly owner-approved plan

**Do not perform the following as part of routine qualification.** Each one
deliberately degrades or interrupts a real activation on production
hardware, and each needs its own explicit go-ahead at the time, not a
standing blanket authorization from this document:

- Deliberately inducing real disk exhaustion to watch the capacity
  preflight refuse for real (the automated fixtures already prove the logic
  with mocked `df`; doing this for real risks exactly the cascading
  failures — Ghostty, git-credential, Steam — this whole PR responds to).
- Killing a genuinely live activation (mid `switch-to-configuration
  switch`, not the test-activation step) to observe real rollback — this
  is a materially different risk than killing during `test`, since `switch`
  is the step that actually changes the persistent boot selection.
- Deploying a deliberately unhealthy candidate to exercise a real,
  non-simulated rollback end to end (the automated fixtures already prove
  the rollback *logic*; this would be the first time it runs against a
  real previous generation on real hardware).
- Repeating the interrupted-transaction `SIGKILL` exercise (Part 2) against
  a real, unsandboxed invocation rather than the integration fixture's
  disposable sandbox: it still runs a real, privileged
  `sudo switch-to-configuration test` against the live system before being
  killed.
  ```bash
  bash "$review" --execute &
  pid=$!
  sleep 2   # give it time to reach test-activation and write the "started" line
  tail -n1 "$HOME/.local/state/helix/isolated-deploy/journal"   # confirm it reads "started"
  kill -KILL "$pid"
  bash "$review" --execute   # must refuse immediately and print archive instructions
  ```
  Then review the real system state by hand (the commands the refusal
  message itself prints), and only once satisfied, archive and retry:
  ```bash
  mv "$HOME/.local/state/helix/isolated-deploy/journal" \
     "$HOME/.local/state/helix/isolated-deploy/journal.reviewed.$(date +%s)"
  bash "$review" --execute
  ```

If the owner decides any of these is worth doing for real, scope it as its
own small, explicit plan first: which exact failure, which exact recovery
commands are ready in advance, and which known-good generation is the
actual fallback if the automation's own recovery path turns out to be wrong
— the thing a physical drill is for.

Record what actually happened for every step above, including negative
results, in a follow-up to this PR or a new doc — per
`docs/survivability-contract.md`, a completed build or an agent's
interpretation is not itself permission to call this deployed or qualified.

## Physical qualification record (2026-12-12, attended, on Helix itself)

PR #168 (this work package) was merged, then Part 1 of the runbook above was
performed attended, exactly as written, with the owner physically present and
operating `sudo` throughout (no TTY was available to the assisting agent, so
every privileged step — `--execute` itself, `bootctl status`, EFI efivars,
`helix-golden-recovery-status` — was run directly by the owner; the agent
prepared each exact command and independently re-verified every result
afterward from its own non-privileged checks and the owner's raw command
output, not a summary of it).

**First attempt** (reviewed revision `5500158`, PR #168's merge): refused
before any mutation —
```
scripts/test-helix-deploy-integration.sh: line 419: bwrap: command not found
```
A real gap, found only by this attended run, not by CI: `shell.nix` had
removed `bubblewrap` on the unverified assumption that Helix already provided
it system-wide. It did not. Fixed in PR #172 (merged), verified under a PATH
stripped of the assisting agent's own tool-sandbox `bwrap`, simulating a real
interactive shell.

**Second attempt** (reviewed revision `5eb9c96`, PR #172's merge): switched
successfully — `readlink -e /run/current-system` changed to the new
candidate, `helix-health --check` passed — but `check_boot_selection` reported
a false "stale EFI override", landing the transaction in `recovery_required`.
Independently diagnosed against the real `bootctl status` output: its
`source:` line appends a parenthetical partition note
(`... (on the EFI System Partition)`) that `effective_id` was retaining
verbatim, so it could never equal `default_id` even when they genuinely
agreed. Fixed in PR #175 (merged), with a regression fixture reproducing the
exact physical-host output, confirmed to fail against the unpatched parser
and pass once fixed. The `recovery_required` journal entry was left
untouched — no EFI variables were ever modified — until the owner
independently re-ran and pasted the raw output of all three privileged checks
below, confirming the real system was already correct and only this
verification step's own string handling was wrong:
```
Default Boot Loader Entry:
         type: Boot Loader Specification Type #1 (.conf)
        title: NixOS (Generation 86 NixOS Zokor 26.11.743.3fa8acbc070d (Linux 6.18.66), built on 2026-12-12)
           id: nixos-7563f48d65f64c91c8030f8ed70886be78030ceabd427195ca69a0482f9703c5.conf
       source: /boot//loader/entries/nixos-7563f48d65f64c91c8030f8ed70886be78030ceabd427195ca69a0482f9703c5.conf (on the EFI System Partition)
      options: init=/nix/store/gs3sqic3vzrlh669sr5v4fgsm49yrdi7-nixos-system-helix-26.11.743.3fa8acbc070d/init ...
```
(the `options:` init target matches the running system's own closure path,
cross-checked independently) and
```
Golden recovery baseline
  ...
Golden recovery readiness: PASS
```
with no `LoaderEntryDefault-*`/`LoaderEntryOneShot-*` efivars present. Only
then was the journal archived (`mv journal journal.reviewed.<timestamp>`,
contents preserved, not deleted or rewritten), per the owner's explicit
authorization and the script's own documented acknowledgement procedure.

**Third attempt** (reviewed revision `14570bc`, PR #175's merge): succeeded
end to end, independently verified afterward:
- `readlink -e /run/current-system /nix/var/nix/profiles/system` →
  `/nix/store/2b9p5n8gd17nfhqdjs83qfx1y24w0jrm-nixos-system-helix-26.11.743.3fa8acbc070d`,
  matching the run's own reported "Current system" exactly.
- `helix-health --check` → PASS.
- Journal: exactly two lines for this transaction —
  `started` then `exit verified_success`, commit `14570bc3`, candidate
  matching the now-running closure, previous matching what was running
  immediately before.
- `check_boot_selection` passed cleanly (no false positive this time).
- Golden recovery readiness: PASS (shown directly in the run's own output).
- Consequential configuration, both independently re-checked after the run:
  `helix-ghostty-config.service` → `success`, with
  `/etc/helix/ghostty/config.ghostty` and
  `~/.config/ghostty/config.ghostty` byte-identical; `helix-git-credential-
  helper.service` → `success`, with the configured helper exactly
  `!gh auth git-credential`.

No reboot, GC, deliberate failure injection, manual EFI override or privilege
expansion occurred at any point in this record. Part 2 (the real,
unsandboxed `SIGKILL` exercise) and Part 3 (risky exercises) were not
performed and remain owner-only, under their own explicit go-ahead, per the
runbook above.
