# Helix health and lifecycle

`helix-health` is a read-only, one-screen report covering NixOS/kernel and the
current generation, NVIDIA status, RAM/zram/swap, local disk space, failed system
and user units, OpenClaw gateway/version, monitoring services, and the selected
pinned Nixpkgs revision. Missing optional session data is
shown as a warning rather than aborting the report. `helix-health --check` is
the non-interactive runtime gate: it verifies the NVIDIA driver, GAMES_NVME, and
the critical SSH, Ollama, monitoring, cooling, and available user-session
OpenClaw services, returning nonzero on failure. Its unit list is generated from
`helix.health.criticalUnits` and `criticalUserUnits`, which each feature
appends to, so disabling a feature also removes it from the gate. Infernalnexus is deliberately
not part of this gate because NAS availability must not determine workstation
boot health.

`helix-update` is the deliberate attended update path. It only operates on
`/home/tristan/Projects/nixos-helix` on `main`, refuses any dirty or untracked
work tree, fast-forwards to reviewed `main`, runs `scripts/check.sh`, builds a
candidate, displays `nvd diff`, and test-activates it. The candidate's own
`helix-health --check` must pass before it is registered in the system profile and
selected for boot; a failed health gate restores the previous running generation
and aborts the update.
It uses `nom` when present and retains raw build output during bootstrap. It
does not schedule or autonomously activate updates, and it does not run GC.

### Deploy reviewed main while the canonical checkout is dirty

`helix-deploy-isolated --execute` is the supported **attended** alternative
when Claude or a human has in-progress modifications in
`~/Projects/nixos-helix`. It fetches GitHub `origin/main`, creates a
temporary detached Git worktree at that exact commit, selects its own
pinned Nixpkgs, validates it, builds the real Helix system, prints an
`nvd diff`, verifies the existing running generation, and then
test-activates/health-checks/registers/switches the candidate.
It protects the previously healthy closure against garbage collection
under `/nix/var/nix/gcroots/helix-known-good` before any activation.
If an activation step fails while the shell is running, it attempts to
restore the old boot profile and running configuration. Power loss or
failure of the rollback still needs manual recovery through systemd-boot.

It deliberately **does not** stash, reset, clean, switch branches in, or
commit anything to the canonical checkout. The operation updates Git's
remote-tracking ref and briefly registers a separate temporary worktree;
it does not incorporate the work-in-progress changes in the new closure.
The temporary worktree is removed only if it remains clean. There is an
exclusive user lock; do not run the regular `helix-update` at the same time.
An unexpected GitHub `origin`, an unclean temporary worktree, a mismatched
running/selected generation or a failed pre-activation health check blocks
promotion. It never runs garbage collection or modifies NAS data.

```bash
helix-deploy-isolated --check      # fetch and quick validate, no activation
helix-deploy-isolated --execute    # attended production activation
```

For the **first installation** of this command, the currently installed
`helix-update` still refuses a dirty canonical checkout. Bootstrap from a
clean independent worktree (no stash/clean of Claude's files):

```bash
git -C ~/Projects/nixos-helix fetch origin main
git -C ~/Projects/nixos-helix worktree add --detach \
  ~/Projects/nixos-helix-deploy origin/main
~/Projects/nixos-helix-deploy/scripts/helix-deploy-isolated.sh --execute
```

If `~/Projects/nixos-helix-deploy` already exists, review that worktree
rather than force-replacing it. This is a one-time bootstrap; subsequent
deployments use the installed `helix-deploy-isolated` executable. Keep a
record of the reported commit and verify `helix-health --check` after
activation. To remove an unchanged bootstrap worktree later, use
`git -C ~/Projects/nixos-helix worktree remove ~/Projects/nixos-helix-deploy`
**after verifying it contains no additional work**.

Helix uses native persistent weekly Nix GC with the existing one-hour randomized
delay and deletes generations older than 14 days. Store optimisation stays
weekly. The 32 GiB workstation uses zstd zram at 50% RAM and priority 100; no
disk swap is created. systemd-oomd watches root and user slices, not system.slice.
Nix builds run at idle CPU priority, so a large local build cannot make the
desktop, a game or a local model stutter.

Memory ceilings follow the global OOM of 2026-12-22 (owner decisions 5
and 11):

- An interactive `claude` started from a terminal or login scope runs in its
  own `claude-<pid>.scope` under the user unit `claude.slice` (MemoryHigh 10G,
  MemoryMax 14G, MemorySwapMax 1G). The ceiling is shared by all such
  sessions; `systemctl --user status claude.slice` shows them. The practical
  sustained ceiling is 10G, not 14G: above MemoryHigh the slice is throttled,
  its memory pressure rises over 60%, and after 30 s systemd-oomd kills the
  whole session scope. The launcher decides from the whole cgroup path, so a
  terminal's nested scope (a Konsole tab, `…/app-org.kde.konsole-N.scope/tab(N).scope`)
  moves too. Sessions started by a user service (the hamLife pilot, Zed) or
  inside a deliberate `systemd-run --scope` stay where they are. If the user
  service manager cannot be reached, `claude` starts in place without the
  ceiling and says so on stderr. To see where the newest session runs (the
  process name is `.claude-wrapped`, so `pgrep -x claude` finds nothing):
  `cat /proc/$(pgrep -n -f claude-wrapped)/cgroup` should end in
  `/claude.slice/claude-<pid>.scope`.
- An agent's own `systemd-run --user --scope` lands outside `claude.slice`,
  because the launcher deliberately leaves `run-*` scopes alone. Agents should
  pass `--slice=claude.slice` (with their own tighter limits) so that work stays
  under the session ceiling.
- `nix-daemon.service` has MemoryHigh 10G, MemoryMax 12G and MemorySwapMax 3G,
  which bounds every local build. A build just over the line slows down rather
  than fails. For an exceptional build, rerun it with `--max-jobs 1 --cores 4`
  (`cores = 0` would still give one derivation `-j16`), or lift the cap until
  the next boot with
  `sudo systemctl set-property --runtime nix-daemon MemoryHigh=infinity MemoryMax=infinity`.

**What is guaranteed.** Each ceiling, on its own, leaves the desktop and games
at least 16 GiB of the 31.25 GiB, counting the zram its swap occupies. That is
**not** guaranteed when a Claude session and a Nix build are both at their
ceilings, which is what happens when an agent runs a build: the build runs in
nix-daemon's cgroup, outside the session's slice, and together they could leave
about 5 GiB. hamComp's compile unit (MemoryMax 8G) is a third consumer; the
gaming arbiter stops it while a game runs.

OpenClaw comes from `openclaw/nix-openclaw` revision
`d3760a6f103642f11e24bc01ee9aec80a0153774`, fetched with a fixed unpacked hash.
Its first-party `nix/packages` definition pins stable OpenClaw 2026.7.1-2. The
configuration asserts a minimum of 2026.6.9, and retains Nix mode, loopback-only
network access, Ollama, secret-file handling, and the existing systemd sandbox.
Inside that sandbox the Helix checkout is writable, but `.git`, `.vscode`,
`.zed` and `.claude` are read-only because they configure commands that run as
`tristan` outside it. OpenClaw can edit tracked files; committing stays a
human step. `helix-update` also disables `core.fsmonitor` and hooks for its
Git commands.

## Failure alerts

Unattended Helix units raise a critical desktop notification when they fail:
the nightly Restic backup and weekly Nix GC and store optimisation. NAS-internal
hamology backups and their recovery watchdog now run on infernalnexus itself;
they are not Helix systemd units and cannot trigger Helix's old backup alerts.
`services/failure-alerts.nix` attaches `OnFailure=helix-failure-alert@%n` to
every unit in `helix.failureAlerts.units` or `userUnits`; each feature
registers its own, as for the health gate. The notification names the unit and
systemd's verdict (exit code, timeout, out of memory), quotes the end of the
failed run's own output and gives the `journalctl` command for details. It is
only sent to a notification server that is already running, so it never starts
one that is still registering at login. A
failure while nobody is logged in is reported at the next graphical login, and
at every login after that until the unit succeeds or the failure is
acknowledged:

```bash
systemctl reset-failed restic-backups-helix.service   # or systemctl --user ...
```

To see an alert without breaking anything:

```bash
sudo systemctl start helix-failure-alert@alert-test.service
```

## Nixpkgs pin

Nixpkgs is pinned in `nixpkgs.json` to an immutable NixOS release tarball and
its hash, so a commit fully determines the system that CI, rebuilds and
`helix-update` build, and any past generation can be rebuilt from its commit.
To update, run `./scripts/bump-nixpkgs.sh` (newest release of the series, or a
named release), check and dry-build, and open a pull request; after it merges,
`helix-update` applies it.

The `Nixpkgs bump` workflow does the first half every week (Sunday morning in
New Zealand, or on manual dispatch): when the channel has a release newer than
the pin, it runs `check.sh --quick` and opens a pull request from
`automation/<release>` with a table of the versions that matter on
Helix (`scripts/nixpkgs-version-summary.sh`), including whether OpenClaw's
Node, CUDA Ollama and the NVIDIA module will rebuild. It only adds: each
release gets one pull request, and a release that already has one, open,
merged or closed, is left alone, so closing a pull request skips that release.
Older bump pull requests still open are listed in the new one for you to close.
Testing on Helix, merging and switching stay manual. It needs **Settings →
Actions → General → Allow GitHub Actions to create and approve pull requests**
enabled once; until then the run fails visibly at the pull-request step and
the next run finishes it.

Routine GitHub CI runs static checks and Nix evaluation/invariants against the
pinned Nixpkgs. It deliberately does not build the complete CUDA-enabled
workstation closure or compile MAME on every pull request.

The expensive closure checks live behind `scripts/check.sh --full`, which is
run on Helix before an alpha is tagged. Its closure uses CPU Ollama and leaves
out emulation and hamCade, but still includes OpenClaw's source-built Node.js
(see `packages/openclaw-gateway-npm.nix`), which no binary cache provides.
Helix builds it once and reuses it until one of its inputs changes, which a
Nixpkgs bump can do; a GitHub-hosted runner timed out compiling it, so the
`Release CI` workflow runs only on manual dispatch and no push or schedule
starts it.
It does not modify Helix.


### NVIDIA driver override

Helix currently pins NVIDIA **620.70.06** explicitly in `hardware/nvidia.nix`
rather than following the driver alias from the pinned Nixpkgs release. This
means a Nixpkgs bump may change the kernel while leaving the NVIDIA driver
version fixed; the module must still build and the candidate must pass the
normal runtime health gate before switching. `scripts/nixpkgs-version-summary.sh`
evaluates the effective Helix configuration, so its NVIDIA row reports this
override rather than Nixpkgs' underlying default.

Do not remove or advance the override merely because Nixpkgs packages a newer
driver. Requalify the candidate on Helix first, with the Xid 109 case file as
the regression reference, then deliberately update or remove the pin. This is
also the path for taking future NVIDIA security or stability updates: the
current override is immutable and will not move automatically.

## Git and repository hygiene

Helix keeps GitHub HTTPS authentication independent of Nix store generations.
The `helix-git-credential-helper` user service rewrites only the GitHub and Gist
host-specific credential helpers to:

```text
!gh auth git-credential
```

The command is PATH-resolved deliberately. Absolute helpers under
`/nix/store/.../gh.../.gh-wrapped` become invalid after those generations are
garbage-collected. Run `helix-git-credential-repair` manually at any time to
repair the same entries immediately; other Git configuration is left untouched.

Remote branch cleanup is explicit and safe-by-construction:

```bash
./scripts/prune-merged-branches.sh
./scripts/prune-merged-branches.sh --delete
```

The first command is a dry run. Deletion is limited to remote branches Git proves
are ancestors of `origin/main`; `main`, `release/*`, `rollback/*`, and open
pull-request heads are preserved. The delete path also enables GitHub's automatic
deletion of merged pull-request branches so the same clutter does not immediately
return. Diverged branches are never deleted by this tool and require deliberate
review.


## Central Netdata

Helix runs a loopback-only Netdata Agent as a streaming child of the Netdata parent on
infernalnexus at `192.168.1.8:19999`. The parent is Helix's only metrics history; the earlier
local Prometheus/Grafana stack was retired.

The child collects native host/process/filesystem/network/sensor metrics plus explicit NVIDIA,
SMART and systemd-unit jobs. Its local database is intentionally short-lived RAM storage; the NAS
parent owns persistent dbengine history and presents both `infernalnexus` and `helix` in one
LAN-local dashboard.

The stream API key is not part of the Nix store. `hamology-netdata-deploy --execute` installs the
shared UUID at `/var/lib/netdata/parent-api-key` with mode 0600. Before that file exists, the local
Netdata service still starts normally with outbound streaming disabled.

The Netdata web interface on Helix binds only to `127.0.0.1:19999`; port 19999 is not opened in
the workstation firewall. Use:

```bash
helix-monitor netdata
```

or the **Helix Monitor** launcher to open the central parent dashboard.
