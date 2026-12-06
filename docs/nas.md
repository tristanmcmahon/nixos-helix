# Infernalnexus NAS

Helix exposes the Synology share `nas1` at the stable local path
`/mnt/infernalnexus/nas1`:

```text
Server:  192.168.1.8
Source:  //192.168.1.8/nas1
Mount:   /mnt/infernalnexus/nas1
SMB dialect: 2.0
Security:     NTLMSSP
```

SMB is the initial transport. A later NFS migration can retain the same local
path, but NFS support is intentionally deferred.

The share uses native NixOS `systemd.mounts` and `systemd.automounts`. Both unit
files exist statically in the system closure, while the CIFS mount itself
remains strictly on demand. Before
first access, `active (waiting)` is the correct automount state. The credentials
file is optional for evaluation, building, and activation, but required for
access. Static configuration and dry activation validate unit construction
only; sustained real-hardware access remains a qualification step.

Real-hardware testing established that the Synology currently rejects SMB 3.0
and SMB 2.1. SMB2 with NTLMSSP gets past dialect negotiation, and brief
real-hardware access has succeeded. Sustained stability still requires runtime
qualification. The mount deliberately pins `vers=2.0` with `sec=ntlmssp`
rather than relying on negotiation. SMB1 remains prohibited. If the Synology is
later configured to support SMB3, test it on real hardware before changing the
NixOS mount option.

## Credentials

Create the machine-local credentials file before activating the configuration:

```bash
sudo install -d -m 0700 /etc/nixos/secrets
sudo install -m 0600 /dev/null /etc/nixos/secrets/infernalnexus-smb
sudoedit /etc/nixos/secrets/infernalnexus-smb
```

Its contents use the CIFS credentials format:

```ini
username=REPLACE_WITH_SYNOLOGY_USERNAME
password=REPLACE_WITH_SYNOLOGY_PASSWORD
# Optional:
domain=WORKGROUP
```

The file must be owned by `root:root` with mode `0600`. It stays outside Git
and the Nix store; evaluation and builds do not require it to exist.

## Activation and use

After provisioning credentials, validate and activate normally:

```bash
./scripts/rebuild.sh dry-build
./scripts/rebuild.sh test
# After real-hardware checks:
./scripts/rebuild.sh switch
```

Boot starts `mnt-infernalnexus-nas1.automount` without contacting the NAS.
Browsing the path or running this command triggers a network mount attempt:

```bash
ls /mnt/infernalnexus/nas1
```

The attempt times out after 15 seconds. An unused successful mount disconnects
after approximately ten minutes, and later access mounts it again.

After temporary activation, Tristan can perform a sustained read-only test
without creating or changing NAS data:

```bash
./scripts/nas-sustained-read-test.sh --run
```

This explicitly opt-in helper safely handles filenames, writes nothing, reads
at most 1 GiB for at most ten minutes, reports progress, and finishes with
`findmnt` plus the relevant unit journals. It intentionally triggers the
automount. Run it only during the manual runtime qualification window, never as
an automated repository check.

Inspect the path and generated units with:

```bash
findmnt /mnt/infernalnexus/nas1
mountpoint /mnt/infernalnexus/nas1
systemctl status mnt-infernalnexus-nas1.automount
systemctl status mnt-infernalnexus-nas1.mount
journalctl -u mnt-infernalnexus-nas1.automount
journalctl -u mnt-infernalnexus-nas1.mount
```

Stop new automounts and cleanly detach an active mount with:

```bash
sudo systemctl stop mnt-infernalnexus-nas1.automount
sudo systemctl stop mnt-infernalnexus-nas1.mount
```

## Troubleshooting

The normal configuration uses systemd automount. For troubleshooting only, the
verified manual diagnostic mount command is:

```bash
sudo mount -t cifs //192.168.1.8/nas1 /mnt/infernalnexus/nas1 \
  -o credentials=/etc/nixos/secrets/infernalnexus-smb,uid="$(id -u)",gid="$(id -g)",file_mode=0664,dir_mode=0775,vers=2.0,sec=ntlmssp
```

After a failed attempt, inspect recent kernel messages with:

```bash
sudo dmesg | tail -n 30
```

Error 95 with “Dialect not supported by server” indicates an SMB dialect
mismatch. Do not use SMB1 as a fallback.

- Authentication errors: verify the credentials file's format, ownership, and
  mode, then inspect the mount unit journal. Do not print the file in logs.
- Network errors: confirm `ping 192.168.1.8` and TCP port 445 reach the NAS.
- Permission errors: local `uid`, `gid`, and mode options only present files as
  `tristan:users`; the Synology account still needs server-side access.
- A failed `ls` is expected when the NAS is offline. Only the automount is
  pulled into boot; explicit network ordering and on-demand isolation keep an
  absent NAS from destabilising boot or the desktop.
- `failed (Result: start-limit-hit)` on `mnt-infernalnexus-nas1.mount` or its
  automount, even though `ping 192.168.1.8` and port 445 both work: a brief
  network interruption (Wi-Fi reassociation, a DHCP renewal, or two processes
  racing to trigger the automount at once) can exhaust systemd's default
  start-rate-limit in a few seconds. Unlike a simple offline NAS, this does
  not self-heal once the network recovers — the automount stays inactive
  until restarted. `systemctl reset-failed` alone is not enough; it only
  clears the failure counter; it does not reactivate the automount:
  ```bash
  sudo systemctl reset-failed mnt-infernalnexus-nas1.mount mnt-infernalnexus-nas1.automount
  sudo systemctl start mnt-infernalnexus-nas1.automount
  ls /mnt/infernalnexus/nas1   # now triggers a fresh mount attempt
  ```
  Anything depending on the share (e.g. `restic-backups-helix.service`) needs
  the same `reset-failed` treatment afterward if it failed as a result.


## Helix DNS via Pi-hole

Helix controls Pi-hole DNS declaratively through the `helix-nixos` option
`helix.networking.pihole`. The normal Helix configuration enables it and uses
the Pi-hole service on infernalnexus as its sole system DNS resolver:

```text
DNS: 192.168.1.8
```

NetworkManager still owns DHCP address and route configuration, but its DNS
processing is disabled so DHCP-provided router DNS cannot bypass Pi-hole.
NixOS owns `/etc/resolv.conf` through `networking.nameservers`.

This is deliberately Helix-only; no router or LAN-wide DNS setting is changed.

The control lives in `configuration.nix`:

```nix
helix.networking.pihole = {
  enable = true;
  address = "192.168.1.8";
};
```

To disable Pi-hole DNS for Helix, set `enable = false` and rebuild. NetworkManager
then resumes its normal DHCP-provided DNS behaviour. Do not hand-edit
`/etc/resolv.conf` or mutate a NetworkManager connection profile for this policy.

Runtime qualification completed on 2026-09-26. Helix resolved ordinary public
names through `192.168.1.8`, resolved hamFence private names through Pi-hole,
and successfully reached the trusted `https://home.alienrobot.org/` ingress
path using normal system DNS.

Useful re-checks are:

```bash
cat /etc/resolv.conf
getent ahostsv4 home.alienrobot.org
curl -fsS -o /dev/null https://home.alienrobot.org/
```

There is intentionally no public fallback resolver. If Pi-hole is unavailable,
DNS failure on Helix makes that failure obvious instead of bypassing filtering.

Rollback immediately with the previous NixOS generation:

```bash
sudo nixos-rebuild switch --rollback
```
