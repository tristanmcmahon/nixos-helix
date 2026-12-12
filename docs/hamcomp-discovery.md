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
  allows DNS to the pinned resolver and TCP 443 to GitHub's published API
  ranges (plus loopback `11434` when inference is enabled) and drops the rest.
  systemd `IPAddressDeny=any` is a second layer;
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

Everything privileged is in this list; nothing else needs the owner.

**1. DSM (owner, once, web UI).** Create a local user `hamcomp-discovery`: no
admin, no applications other than SMB, no quota exemptions, a long random
password. Grant it **no** share permission on anything except `nas1`, and on
`nas1` restrict it with folder permissions: *Traverse folders / execute files*
only on `data`, `data/hamcomp` and `data/hamcomp/autonomy`; *Read/Write* on
`data/hamcomp/autonomy/discovery` only (create that directory if absent). The
acceptance script verifies the sibling denial; it cannot configure DSM.

**2. Credentials (root, Helix).**

```bash
sudo install -d -m 0700 -o root -g root /etc/nixos/secrets
sudoedit /etc/nixos/secrets/hamcomp-discovery-smb   # username=hamcomp-discovery / password=...
sudo chmod 0600 /etc/nixos/secrets/hamcomp-discovery-smb
```

**3. Enable (owner, Git, then rebuild).** Merge hamComp's integration PR and
this Helix PR; set
`helix.hamcomp.discovery = { enable = true; inference.enable = true; };` in
`configuration.nix`; follow the normal Helix promotion flow
(`./scripts/rebuild.sh test`, `helix-health --check`, then `switch`).

**4. Accept (root, idle host).**

```bash
sudo hamcomp-discovery-accept
```

It verifies the credentials file, loads the egress table, proves from the
server side that the dedicated account cannot read sibling NAS data (`nas1`,
`data`, `hamcomp`, `autonomy`, `media`, `backups`, `roms` — mounted read-only,
unmounted immediately), runs the sandboxed probe (identity, no capabilities,
dedicated mount identity, atomic replace in the subtree, denied paths, denied
egress to the Internet, NAS, LAN services and loopback), runs the gate in its
pre-marker mode, installs the marker, then performs one attended tick through
the real unit and validates the catalogue. A failed attended tick removes the
marker again. Nothing it does writes outside the dedicated subtree.

**5. Schedule (owner, Git).** Set `timer.enable = true`; rebuild. Ticks run
every six hours (initial default) with no notification. Inspect with
`journalctl -u hamcomp-discovery` or the NAS catalogue
(`/mnt/hamcomp-discovery/catalogue.json`).

## Limits and open qualification

- Egress allows GitHub's published API ranges, not api.github.com by name; a
  moved range makes the worker defer, never widen. The worker's own code also
  accepts exactly one URL shape.
- The ACL separation is DSM-side; acceptance proves it by observation at one
  point in time, not continuously.
- The vendored snapshot must be refreshed from a merged upstream commit with
  `scripts/vendor-sync.sh hamcomp <commit>`; until hamComp's commit is pushed
  upstream the recorded commit is not yet fetchable from GitHub.
- No game builder, publisher, NVMe quota or verifier exists yet; discovery
  alone does not meet the playable-game criterion.
