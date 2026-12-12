# NAS-first console emulation

Helix's generic emulation profile is deliberately **console-only**. Arcade/MAME
belongs to the separate `hamCade` project and must not be reimplemented here.

The console subsystem is controlled by:

```nix
helix.emulation.enable = true;
```

Setting it to `false` removes the console ROM automount, emulator launchers,
helper commands and preparation service from the next NixOS generation. It does
not delete NAS data or local emulator state.

## Ownership boundary

`nixos-helix` owns the Helix host integration for console emulation:

- the read-only `//192.168.1.8/nas1/roms` automount at `/mnt/infernalnexus/roms`;
- console launchers and packages;
- console saves, states, screenshots, metadata and emulator state below
  `/mnt/games_nvme/emulation`;
- bounded discovery of the mounted console library;
- optional metadata scraping for supported console systems.

`hamCade` exclusively owns arcade:

- MAME/libretro-MAME runtime policy;
- ES-DE arcade presentation;
- MAME DAT/XML interpretation and ROM auditing;
- arcade curation, playlists, artwork and descriptions;
- arcade saves, favourites, history and other application state.

The generic Helix emulation profile therefore exposes no standalone MAME
launcher, arcade DAT indexer, arcade audit command, arcade scraper target or
arcade state tree. The `helix.hamCade.enable` integration is separate.

Existing arcade-shaped directories left below `/mnt/games_nvme/emulation` by
older generations are not deleted automatically. They are historical mutable
state and require an explicit cleanup decision.

## Storage contract

The authoritative console ROM library is the `roms` directory of the `nas1`
share (DSM `/volume1/nas1/roms`; 23 platform directories as of 2026-12-12). It
is automounted read-only at `/mnt/infernalnexus/roms` through a CIFS subpath
mount, so the path consumers use is unchanged.

History: Helix originally mounted the separate DSM shared folder `roms`
(`//192.168.1.8/roms`). That folder contains only a 0-byte `test` placeholder,
so `/mnt/infernalnexus/roms` appeared empty even though the mount was healthy
and read-only. The library was never moved into it. Mounting the library's
real path repairs Helix without moving, copying or deleting any NAS data. If
the owner later relocates the library into the dedicated share, change
`shares.roms.source` in `config/infernalnexus.nix` and run `helix-roms-check`.
(The MiSTer `tfpga` setup mounts `//192.168.1.8/roms` itself and is unaffected
by this change; it presumably shares the same emptiness until the DSM data is
placed there.)

`helix-roms-check` is the physical acceptance check. It never writes and
exits 0 only when the expected source is mounted read-only and populated
(at least 5 non-empty platform directories and 100 non-empty files); 2 means
unmounted, a bare automount stub or the wrong share, 3 means the right share
is mounted but empty or only placeholders, 4 means it is not read-only and 5
means it cannot be listed.

Writable console state lives below `/mnt/games_nvme/emulation`. The
preparation helper resolves available PS2, PS3, PS4 and SNES directories from
the NAS into stable local symlinks while keeping the source collection
read-only.

## Public commands

The generic profile currently provides:

```text
helix-emulation-discover
helix-emulation-prepare
helix-emulation-scrape
helix-emulation-status
helix-pcsx2
helix-rpcs3
helix-shadps4
helix-retroarch
```

`helix-emulation-scrape` supports PS2 and SNES metadata generation. PS3 and
PS4 remain launcher-managed without an automated Skyscraper path.

Arcade is launched and maintained through the separate `hamcade` command.

## Activation

After changing the console profile, activate it through the normal Helix
workflow:

```bash
./scripts/dev-shell.sh --run './scripts/check.sh'
./scripts/rebuild.sh test
# After runtime validation:
./scripts/rebuild.sh switch
```

A successful evaluation proves configuration consistency, not that every
physical controller, ROM or emulator behaves correctly. Keep live validation
separate from repository checks.
