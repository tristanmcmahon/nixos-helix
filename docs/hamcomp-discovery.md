# hamComp discovery worker

Helix's integration for hamComp's first persistent worker: an A0 discovery tick
that reads three public GitHub topic pages, dedupes candidates and checkpoints a
bounded catalogue on the NAS. It runs no upstream code, touches no ROM or game
library, holds no credentials for GitHub, and installs or approves nothing.
hamComp owns the application (`vendor/hamcomp`, recorded in
`vendor/sources.json`); Helix owns only what is described here. The module is
`services/hamcomp-discovery.nix`, disabled by default.

## What enabling declares (and what it does not)

`helix.hamcomp.discovery.enable = true` declares, and nothing more:

- user and group `hamcomp-discovery` (uid/gid 3401, no groups, no shell);
- an on-demand SMB mount `/mnt/hamcomp-discovery` of
  `//192.168.1.8/nas1/data/hamcomp/autonomy/discovery`, using a **dedicated**
  account from `/etc/nixos/secrets/hamcomp-discovery-smb`, mounted `nosuid,nodev,noexec`
  with every file owned by the worker identity. The worker never sees the owner's
  `nas1` mount, which maps every file to tristan and is world-readable;
- `hamcomp-discovery-egress.service`: an nftables table that, for that uid only,
  allows DNS to the pinned resolver and TCP 443 to the public addresses
  `api.github.com` resolves to (refreshed by root from DNS before every start;
  private, loopback and link-local answers are discarded so a poisoned answer
  cannot open the LAN or the NAS), plus loopback `11434` when inference is
  enabled, and drops the rest;
- `hamcomp-discovery.service`: a sandboxed oneshot (no capabilities,
  `ProtectSystem=strict`, owner NAS, NVMe, home and secrets inaccessible,
  512 MiB, 25% CPU, idle I/O) whose `ExecCondition` is a root-run gate from the
  Nix store. Exit 2 (NAS down, fetch failed, model declined) is a silent
  recorded deferral;
- `hamcomp-discovery-probe.service`: the same sandbox, running a negative-test
  containment probe, used only during acceptance;
- the `hamcomp-discovery-accept` command.

It does **not** install the qualification marker, create the timer, or run
anything. Until the marker exists the gate skips every start.

## The gate (`scripts/hamcomp-discovery-gate.sh`)

Root-run from the store, so the worker cannot alter it. Fail-closed skips when:
the marker is missing, not root-owned, or does not equal this closure's identity
(code, source, sandbox, rules, probe, hamLLM or inference setting changed —
re-acceptance required); `/etc/hamcomp/change-freeze` exists; the default route
is not the home LAN or the resolver is not the pinned one; the egress table is
not loaded; load, memory or interactive programs (games, emulators) indicate
the owner is using the machine. The inference tier additionally requires the
running Ollama to prove `OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_NO_CLOUD=1`,
loopback-only listeners and an idle GPU. There is no remote fallback.

Stop controls: `sudo touch /etc/hamcomp/change-freeze` (immediate, survives
reboot), or `systemctl stop hamcomp-discovery.timer hamcomp-discovery.service`.

## One-time attended commissioning

**1. DSM (owner, once, web UI).** Create a local user `hamcomp-discovery`: no
admin, no applications other than SMB, a long random password. Grant it
**no** share permission except `nas1`, and on `nas1` restrict it with folder
permissions: *Traverse folders / execute files* only on `data`, `data/hamcomp`
and `data/hamcomp/autonomy`; *Read/Write* on
`data/hamcomp/autonomy/discovery` only (create that directory if absent).
Acceptance verifies the sibling denial; it cannot configure DSM.

**2. Everything privileged, in one attended session** (from a clean checkout of the
merged branch, host idle, games closed):

```bash
./scripts/hamcomp-commission.sh --inference     # omit --inference for discovery only
```

It runs as you and calls `sudo` only for: installing the credentials file
(you type the DSM password once; it travels over stdin, never a command line
or log), a temporary `nixos-rebuild test` with the worker enabled for this
boot only, `helix-health --check`, physically qualifying the corrected ROM mount
(`helix-roms-check`, releasing the old mount if needed, plus hamComp's own
matcher), creating the build workspace (see below) and
`hamcomp-discovery-accept`. The session exits non-zero if the ROM archive
fails qualification or the workspace check fails; a workspace that merely
cannot fit yet is reported as BLOCKED. Acceptance
verifies the credentials file, loads the egress table, proves server-side that
the dedicated account can mount its own subtree and cannot read sibling NAS
data (`nas1`, `data`, `hamcomp`, `autonomy`, `media`, `backups`, `roms`,
mounted read-only and unmounted immediately), runs the sandboxed probe
(identity, no capabilities, dedicated mount identity, atomic replace in the
subtree, denied paths, denied egress to the Internet, NAS, LAN services and
loopback), runs the gate in its pre-marker mode, installs the marker, then
performs one attended tick through the real unit and validates a fresh
catalogue. A failed tick removes the marker again. Nothing it does writes
outside the dedicated subtree. A reboot reverts to the committed (disabled)
configuration.

**3. Promote (owner, Git).** Set
`helix.hamcomp.discovery = { enable = true; inference.enable = true; timer.enable = true; };`
and follow the normal reviewed flow. The marker is bound to the worker closure,
so promotion with different code or sandbox requires re-running step 2. Ticks
then run every six hours with no notification. Inspect with
`journalctl -u hamcomp-discovery` or `/mnt/hamcomp-discovery/catalogue.json`.

## Build workspace (kernel-enforced ceiling)

`helix.hamcomp.workspace.enable` declares a loop-mounted ext4 image,
`/mnt/helix_ssd_a/.hamcomp-workspace.img`, at `/mnt/hamcomp-workspace`. The
filesystem size is the ceiling: the kernel enforces it independent of the
worker, and `hamcomp storage-check` re-verifies the mount, backing file, host
device, size and the host's live headroom. 20 GiB is a maximum, not a
requirement. The one-shot creator sizes the image from what the host can spare
above the owner's headroom reserve (greater of 10% of the disk or 50 GiB, plus
a 2 GiB margin), starts at 8 GiB, never resizes, reformats or deletes an
existing image, and writes nothing when it cannot fit (it prints what to free).

Placement, measured 2026-12-12: games_nvme had 89.1 GiB free against a 91.6 GiB
reserve (no image can fit without breaching headroom), helix_ssd_a had 107 GiB
free (about 15 GiB spare), so the host is `helix_ssd_a`. Change
`helix.hamcomp.workspace.host` (and `hamcomp.paths.WORKSPACE_HOSTS`) together,
in a reviewed change, if that ever needs to move.

## Limits and open qualification

- Egress follows DNS for api.github.com (GitHub's API lives on rotating cloud
  addresses). The trade-off is trust in the pinned resolver for *which public
  address* is allowed; the worker still verifies TLS for that hostname and its
  code accepts exactly one URL shape.
- The ACL separation is DSM-side; acceptance proves it by observation at one
  point in time, not continuously.
- The vendored snapshot is reproducible with `scripts/vendor-sync.sh hamcomp <commit>`
  (verified byte-identical for the recorded commit); refresh it after hamComp merges.
- No game builder, publisher, NVMe quota or verifier exists yet; discovery
  alone does not meet the playable-game criterion.

## Closure identity scope

The qualification marker binds the worker's closure. That closure contains only
the vendored modules the worker imports (`__init__`, `discovery_worker`,
`local_advice`, `paths`, `storage`, `sources/github`), selected at the source
with `lib.fileset`. hamComp's build, verifier, launch and game code in the same
vendored snapshot cannot change it, so game-side vendor refreshes never require
re-commissioning; a change to a worker module, the sandbox, the rules or the
gate does.

## Commissioning record (2026-12-13)

Physically commissioned on Helix against Infernalnexus with the dedicated
`hamcomp-discovery` account. Recorded outcomes, including defects found and
fixed on the way, so the evidence is not just "it passed":

- DSM layout: the owner's folders had been created as `data/hampcomp` (typo);
  renamed to `data/hamcomp` over SSH (empty directories only).
- Containment: with the original inherited `everyone: allow rwxpd` entries the
  account could read nearly all of `nas1` (matrix: 12 leaks). 39 narrow,
  account-specific deny entries (`scripts/hamcomp-nas-contain.sh`, backed up
  under `data/hamcomp/autonomy/acl-backups/`, reversible with `rollback`) closed
  every leak; the final matrix shows own-subtree create/replace/read/delete
  PASS and all 13 other paths unlistable/unreadable. A first, over-broad deny
  on the parents broke the prefix mount and was narrowed to list/write/create/
  delete.
- Sandbox probe: all checks PASS (identity, no capabilities, mount identity,
  atomic replace, no access to other paths and secrets, egress only to the
  resolver and the addresses api.github.com resolves to, loopback only to
  Ollama).
- Defects found by physical testing and fixed: egress ranges that GitHub's
  DNS answers fell outside of (now DNS-refreshed, public-only allow-set);
  `getent` missing from the refresh; probe checks that misread systemd stubs;
  an awk builtin-name collision in the gate; the gate's GPU query being blocked
  by the unit's closed device policy; `helix-roms-check` SIGPIPE on a large
  library; the workspace check confusing the automount stub with the mount.
- Attended tick through the real unit: gate admitted, 110 candidates
  checkpointed to the NAS catalogue, two classified by local `gpt-oss:20b`
  (no remote model), unit result `success`.
- ROM archive: mounted from `//192.168.1.8/nas1/roms` read-only, 23 populated
  platform directories; `Super_Mario_64_(U)_[!].v64` matches the reviewed
  sm64ex recipe ROM (sha1 `9bef1128…`).
- Workspace: 8 GiB fixed-size image on `helix_ssd_a` (host free 106 GiB against
  a 92 GiB reserve), verified by `hamcomp storage-check`.

Still not claimed: the build worker, independent verifier host and promotion
authority are separate work; no game has been built or played from this
pipeline; the shared HMAC verifier key is not yet provisioned.

## Catalogue research tier (2026-12-13)

The worker now also investigates up to three catalogue candidates per tick:
it fetches the public README (the only added URL shape, `/repos/<owner>/<repo>/readme`,
no query, no redirects) and asks local hamLLM what the repository actually
implements. README text and repository metadata are untrusted data; the reply
must be strict JSON, the supporting quote must be a literal substring of the
supplied evidence, and a claimed game title must appear in that evidence.
`gpt-oss:20b` answers first and `gemma4:12b` is consulted only if it fails.
Nothing falls back to a remote model. Ticks run every 20 minutes behind the
same idle gate while the backlog is worked through (about 6 GitHub requests per
tick against the 60/hour unauthenticated limit); return the timer to six hours
once the first pass completes. Worst case per tick is about eight minutes, so
the unit allows 600 s.

Research is two-stage: projects whose README does not identify the game get
one deeper pass (repository metadata and the upstream project's README, found
from the GitHub fork parent or the single project the description links to),
adding the `/repos/<owner>/<repo>` URL shape (still api.github.com, no query, no
redirects). The same call extracts maturity stage and player-supplied asset
requirements only when a literal quote supports them. Worst case is about three
requests per project, 12 per tick, 36 per hour against the 60 per hour limit.

## Egress hosts and review scores (2026-12-13)

The root-managed egress allow-set now covers two hosts: `api.github.com` and
`en.wikipedia.org` (owner-approved, for cited Metacritic review scores through
two pinned query shapes; see hamComp `docs/desktop.md`). Addresses for both are
refreshed from DNS before every start with the same public-only filter, and the
probe asserts that each host is reachable and everything else is not. The worker
closure gains `reviews.py`.
