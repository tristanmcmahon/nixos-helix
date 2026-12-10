# Deployment integrity (GitHub issue #167)

This is the engineering record for issue #167: making the existing attended
deployment path produce trustworthy, machine-verifiable outcomes before PR
#160 (supervised autonomy) progresses beyond policy fixtures. It is a
prerequisite for that work, not an extension of its privileges. Nothing in
this PR merges, deploys, changes the boot default, reboots, or touches the
real ESP/EFI variables/recovery profiles/golden baseline.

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
  identity or health.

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
their failure during Zokor was invisible to `helix-health --check` — not a
gate bug, but a reason the deployment-level hardening below (capacity
preflight, same-filesystem atomic writes) matters independently of the
health gate.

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
directory, verify the copy with `cmp`, `chmod`, then `mv` into place. A
failed `cp` now only ever leaves a harmless orphaned temp file; it can
never truncate or corrupt the file Ghostty actually reads.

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
pre-existing gap of its own) and no capacity preflight either. This PR
deliberately does **not** change `helix-update.sh` or `rebuild.sh`: issue
#167's own evidence section names `helix-deploy-isolated.sh` specifically,
and duplicating the same hardening into a second script within this PR
would widen it well past "small, comprehensible changes" for a single
engagement. `helix-update.sh` carries the same class of gap and is called
out here as explicit follow-up scope, not silently left unaddressed.

## Outcome contract (Work Package A deliverable)

Every `--execute` run of `helix-deploy-isolated.sh` ends in exactly one of
four outcomes, defined in the script's own header comment and enforced by
its control flow (not just documented separately):

| Outcome | Meaning | Who acts next |
| --- | --- | --- |
| `verified_success` | Candidate is running, selected, healthy, and the effective boot default references it. | No one; routine. |
| `rejected_before_mutation` | Stopped by validation (origin, dirty worktree, quick checks, capacity, pre-existing generation mismatch) before any system mutation. | No one; safe to retry. |
| `verified_rollback` | Activation failed or was unhealthy; the previous generation was restored and *independently confirmed* running and healthy (not just that the restore commands exited zero). | No one; investigate why the candidate failed, at leisure. |
| `recovery_required` | The outcome is uncertain: rollback could not be verified, or activation succeeded but the effective boot default is ambiguous. | The owner, immediately, using the printed exact commands. Never looped or retried automatically. |

`--check` performs no mutation and never touches the journal; only
`--execute` has an outcome to track.

### The deployment journal

A small, private (`0700`), append-only, tab-separated file at
`$HOME/.local/state/helix/isolated-deploy/journal`: one line per terminal
outcome (timestamp, commit, candidate closure, previous closure, previous
profile, phase, outcome). It contains store paths and a commit hash —
no secrets, no tokens, no credentials.

Its only purpose is **discoverability of an interrupted transaction**, not
automation: nothing in this script ever reads the journal to decide what to
do next. A non-terminal `switch started` line is written immediately before
the first mutating activation command (`switch-to-configuration test`), not
only at exit — a run killed outright (`SIGKILL`, power loss) during or
after that point never reaches its own `EXIT` trap, so this line, not a
stale success from a previous run, is what the next invocation finds. The
*next* invocation of `--execute` checks the last line's
outcome before doing anything else; if it is not one of
`verified_success` / `verified_rollback` / `rejected_before_mutation` (which
includes "no entry at all," correctly treated as resolved), it refuses to
start and prints the exact commands to inspect the real system state,
followed by the exact `mv` command to archive the journal once reviewed.
This is deliberately not a flag or a "resume" mode — acknowledging an
interrupted transaction is a manual act, matching
`docs/survivability-contract.md`'s "no autonomous disk, credential or
filesystem changes."

## Work package B — bounded hardening (what changed and why)

### Capacity preflight, before build and again before activation

`check_capacity`/`preflight_capacity` in `scripts/helix-deploy-isolated.sh`
check available bytes (always) and inodes (where the filesystem reports
them) on `/`, `/nix/store`, `$HOME` (skipped if it shares a mountpoint with
`/`, to avoid a redundant duplicate check), and `/boot`. Floors are fixed,
conservative numbers, not a figure computed from the specific build:

- 8 GiB on `/` and `/nix/store` reuses the exact floor
  `scripts/reinstall/preflight.sh` already treats as unsafe for a build,
  rather than maintaining two different numbers for the same judgment.
- 1 GiB on `$HOME` generously covers the home-generated-configuration
  writers Helix owns (Ghostty, git credentials), each a few kilobytes.
- 256 MiB on the ESP covers one more kernel+initrd pair, consistent with
  `configurationLimit = 2` (`system/boot.nix`).
- Inode floors (10,000) are far below a healthy ext4's free-inode count but
  catch real exhaustion. FAT32 (the ESP) reports no inode accounting at
  all; a measured `itotal` of `0` is treated as "not applicable" and
  skipped, never as a failure.

A `df` that cannot be measured (wrong output, missing filesystem) fails
closed — refuses activation — rather than assuming capacity is fine.
Honestly reported limitation: these are fixed floors reused from existing
project precedent, not dynamically derived from the actual candidate's
closure-size delta; the issue's phrase "measured requirements" is satisfied
only to the extent that the floors are measured *disk state*, not a
per-build requirement computed from the diff.

### Post-switch verification, false-green detection, and the boot default

After `switch-to-configuration switch` returns, the script now:

1. Re-reads `/run/current-system` and the selected profile and confirms
   both equal the candidate — catching a `switch` that exits `0` without
   actually landing on the candidate.
2. Re-runs `helix-health --check` against the *now-current* system — a
   "false-green activation" (exit `0`, but the resulting runtime is
   unhealthy) is caught here, independent of `switch-to-configuration`'s
   own exit status.
3. Only once both pass does `rollback_needed` clear. Rollback protection
   stays active through the entire window above, exactly as the issue
   asks; a failure at either step rolls back, verified (see below).
4. Separately, `check_effective_default` queries `bootctl status` and
   confirms the default entry's `options:` line references the candidate's
   own closure (`init=$candidate/init`). **This check does not clear or
   gate `rollback_needed`.** By the time it runs, the running system is
   already confirmed correct and healthy (step 2); an ambiguous boot
   *pointer* does not mean the running *system* is wrong, and
   `docs/boot-menu.md`'s own prior investigation establishes that the fix
   for a stale/ambiguous default is always `bootctl set-default`, never a
   system rollback — rolling back here would discard a good switch to
   "fix" an unrelated EFI variable. A failure here is reported as
   `recovery_required` with the exact attended commands, and the script
   stops; it never corrects the EFI variable itself, per the issue's
   explicit "no automatic EFI variable correction."

   Honest note on interpretation: the issue's wording ("keep rollback
   protection active until final post-switch verification: ... effective
   boot default and protected recovery readiness as a separate attended
   deployment check") admits a second reading where the boot-default check
   is *also* meant to gate rollback. This PR deliberately chose the
   non-rollback-triggering reading, for the reason above. If the owner
   intended the other reading, that is a small, easily-revisited change to
   where `rollback_needed=0` is set relative to `check_effective_default`.

### Verified rollback

`verified_rollback_restore` issues the restore commands step by step, and
**independently confirms each step** rather than trusting its exit code:
the profile set, the switch, then re-reading both `/run/current-system`
*and* `/nix/var/nix/profiles/system` against the protected previous
closure (not just one of the two — a profile pointer and a running system
can diverge independently), then re-running that generation's own
`helix-health --check`. Only once all of these pass is the outcome
`verified_rollback`. Each failure mode (profile set failed, switch failed,
selected/running mismatch, unhealthy) prints its own specific attended
recovery commands rather than one generic message, so the operator knows
which step actually needs attention. An expired `sudo -n` credential fails
immediately (never prompts) and is caught by the first step. Any failure
yields `recovery_required`, with no retry loop, no broadened privilege, no
autonomous reboot.

### Testability refactor

All of the above is implemented as pure, parameterised functions
(`check_capacity`, `preflight_capacity`, `check_effective_default`,
`journal_write`, `journal_last_outcome`, `journal_is_resolved`,
`verified_rollback_restore`) defined before `main()`. The script's
imperative body (argument parsing, the real origin allow-list check, the
real fetch, build and activation) now lives inside `main()`, called only
when the file is executed directly (`[[ ${BASH_SOURCE[0]} == "$0" ]]`), not
when sourced. This lets `scripts/test-helix-deploy-safety.sh` source the
real file and call the real functions with mocked `df`/`sudo`/`bootctl` on
`PATH`, without needing a real git remote (the origin allow-list is
intentionally not weakened for testability), a real build, or real `sudo`.

## Work package C — adversarial qualification

| Scenario | Fixture | Mechanism |
| --- | --- | --- |
| Low bytes before build/activation | `test-helix-deploy-safety.sh` | Mocked `df` |
| Low inodes | same | Mocked `df` |
| Filesystem with no inode accounting (ESP) | same | Mocked `df` reporting `itotal=0` |
| Unmeasurable filesystem (fails closed) | same | Mocked `df` exiting nonzero |
| Boot default matches candidate | same | Mocked `sudo bootctl status` |
| Documented default-selection collision | same | Mocked `sudo bootctl status` returning a bracketed named-profile title |
| `bootctl` unavailable | same | Mocked `sudo` exiting nonzero |
| Verified rollback (clean) | same | Mocked `sudo`, a real stub `switch-to-configuration`/`helix-health` tree |
| Rollback's own `switch-to-configuration` fails | same | Stub exits nonzero |
| Expired sudo credential during rollback | same | Mocked `sudo -n` exits nonzero outright |
| Interrupted/non-terminal transaction is discoverable | same | Direct journal-file manipulation |
| Zero-byte/partial writer output never corrupts the live file | `test-helix-ghostty-config.sh` | Mocked `cp` truncates its target then fails, proving the target was always the temp file |
| Writer success path, repeated runs, local edits preserved, backup-once semantics | same | Real `coreutils` against disposable directories |
| Origin allow-list refusal before any fetch/worktree/sudo | `test-helix-deploy-isolated.sh` (pre-existing, unchanged) | Real git, untrusted remote |
| Real package builds (catches Nix-level packaging mistakes) | `tests/isolated-deploy-package.nix`, `tests/ghostty-config-package.nix` | `nix-build` of just the small wrapper, not the full system |

All of the above run as part of `scripts/check.sh --quick` (added to
`scripts/checks/static.sh`'s fixture list) and therefore on every push/PR
via `.github/workflows/ci.yml`, plus their own targeted, path-filtered
workflows (`isolated-deploy-check.yml`, extended; the new
`ghostty-config-check.yml`) that additionally build the real installed
commands. None of these fixtures touch a real filesystem at capacity, a
real ESP, or real `sudo` — they mock exactly the boundary that would
otherwise require inducing real ENOSPC or activation failure on the host,
per the issue's explicit prohibition on doing that for real.

**What these fixtures do not and cannot prove:** a simulated interruption
(a mocked command returning nonzero, or a manually truncated journal) is
not proof of behavior under a real power loss or `SIGKILL` at an arbitrary
instruction boundary. The fixtures prove the *logic* is correct given the
failure modes they inject; they do not prove, and do not claim to prove,
that a real interruption always lands on one of those exact boundaries.

## Self-review (adversarial, before handoff)

A high-effort adversarial review of this diff found and fixed, in order of
severity:

- The journal never wrote a non-terminal entry before mutation began, so a
  `SIGKILL`/power-loss during activation would leave the *previous* run's
  already-resolved line as the last one — the opposite of "discoverable."
  Fixed by writing `switch started` immediately before the first mutating
  command; guarded by a structural test asserting that ordering.
- `verified_rollback_restore` checked only `/run/current-system`, not the
  selected profile, so a rollback could be reported verified while the
  *next* boot would still select the wrong generation. Fixed to check both,
  and to give each failing step its own specific diagnostic.
- `on_exit`'s own journal write was unguarded under the script's `set -e`;
  a journal write failing under disk exhaustion (the exact incident class
  this PR hardens against) would have skipped worktree/scratch cleanup.
  Fixed with an explicit `|| true`.
- The two new GitHub Actions workflows invoked the new test scripts as
  `./scripts/....sh`, but those files are intentionally non-executable
  (matching `scripts/test-helix-health.sh`'s convention) and are run via
  `bash scripts/...sh` everywhere else, including `check.sh`. The `./`
  invocation would have failed with "Permission denied" in CI specifically,
  while passing locally. Fixed to use `bash` consistently.
- The Ghostty writer's `.pre-nixos` backup copy still wrote directly onto
  its destination (`cp -p`) two lines below the `atomic_install` helper
  written specifically to close that exact hazard. Fixed to use the same
  helper.
- Reviewed and dismissed as not a real issue: a claim that
  `check_effective_default`'s `[[ $options == *"init=$candidate/init"* ]]`
  treats glob metacharacters in `$candidate` as wildcards. Verified
  directly (`bash`'s own documented behavior: quoting part of a `[[ ]]`
  pattern forces that part to match literally) — the quoting already in
  place is correct, and Nix store paths cannot contain glob metacharacters
  regardless.

Not fixed, left as nits: `check_capacity`'s three `df`-field-measurement
blocks (avail/itotal/iavail) repeat the same parse-and-validate shape; a
shared helper would be marginally shorter but was judged not worth the
churn this late in the change. `check_effective_default` parsing
`bootctl status` prose instead of structured output was already an
acknowledged, documented limitation (see below), not a new finding.

## Residual limitations, reported honestly

- `helix-update.sh`/`rebuild.sh` carry the same class of gap (no capacity
  preflight, less rigorous rollback verification) and were not hardened in
  this PR — explicit follow-up scope, not a silent omission.
- Capacity floors are fixed and reused from existing precedent, not
  computed from the specific candidate's closure-size delta.
- `check_effective_default`'s parsing of `bootctl status`'s
  `Default Boot Loader Entry:` / `options:` stanza is based on the format
  already documented and used in `docs/boot-menu.md`, but has only been
  exercised against mocked output in this engagement, not the real
  command on Helix — physical qualification below must confirm the real
  field layout matches.
- The boot-default check's non-rollback-triggering design is a judgment
  call on ambiguous wording in the issue; see Work Package B above.
- Steam's SIGSEGV during Zokor remains unreproduced; its relationship to
  the disk exhaustion is plausible, not proven.
- The journal proves a transaction is discoverable; it does not and cannot
  prove anything about the system state at the exact moment of a real,
  physical interruption, only that the next run will refuse to proceed
  silently past one.

## Attended physical qualification runbook (owner-only; not performed here)

Nothing in this engagement activates, reboots, or touches the real ESP/EFI
variables. The following must be performed on Helix itself, attended, once
this PR is reviewed — this is the acceptance milestone the issue
distinguishes from implementation:

1. **Confirm starting state.**
   ```bash
   readlink -e /run/current-system /nix/var/nix/profiles/system
   helix-health --check
   df -h / /nix/store /boot
   ```
2. **Dry-run the new gate with `--check`** (no activation, confirms the
   quick validation path and that the journal is untouched):
   ```bash
   helix-deploy-isolated --check
   ls -la "$HOME/.local/state/helix/isolated-deploy/journal" 2>&1 || true
   ```
3. **Run a real `--execute`** on a reviewed, merged candidate from this
   branch (after it is actually merged — not from this draft):
   ```bash
   helix-deploy-isolated --execute
   ```
   Confirm the capacity preflight messages appear twice (before build,
   before activation), confirm `Rollback protection stays active...`-class
   messaging reads sensibly, and confirm the run ends with
   "Successful isolated deployment" or a clearly printed `recovery_required`
   with exact next steps — never a silent, ambiguous exit.
4. **Inspect the journal** and confirm exactly one new line was appended
   with `outcome=verified_success` (or the correct alternative):
   ```bash
   tail -n1 "$HOME/.local/state/helix/isolated-deploy/journal"
   ```
5. **Confirm the effective boot default independently**, matching what
   the script itself checked:
   ```bash
   sudo bootctl status | grep -A6 'Default Boot Loader Entry'
   ```
6. **Exercise the interrupted-transaction gate for real**, once, in a
   disposable way: start `helix-deploy-isolated --execute`, interrupt it
   with `Ctrl-C` during the `test-activate` step (before `rollback_needed`
   would be cleared), then run `helix-deploy-isolated --execute` again
   immediately and confirm it refuses to start and prints the archive
   instructions, rather than silently proceeding.
7. **Exercise a real rollback once**, deliberately, on a candidate chosen
   to fail its own candidate health check (for example, temporarily point
   `criticalUnits` at a unit that cannot be active), and confirm the
   printed "Rollback verified" message, then confirm manually:
   ```bash
   readlink -e /run/current-system   # must be the previous, protected closure
   helix-health --check
   ```
8. **Confirm Ghostty's writer behaves identically on the real host** after
   a normal login (no special action needed — it is a `oneshot` user
   service): `systemctl --user status helix-ghostty-config.service`, and
   confirm `~/.config/ghostty/config.ghostty` is present and matches
   `/etc/helix/ghostty/config.ghostty`.

Record what actually happened for each step, including negative results,
in a follow-up to this PR or a new doc — per `docs/survivability-contract.md`,
a completed build or an agent's interpretation is not itself permission to
call this deployed or qualified.
