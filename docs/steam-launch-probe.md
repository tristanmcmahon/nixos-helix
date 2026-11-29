# Steam launch-shell identity probe (unqualified experiment)

## Purpose

This branch explores the Steam game-launch-shell boundary **before** attempting
to add automatic OpenGL MangoHud recording. The previous attempt in PR #142
assumed the calling convention and wrapped the shell in MangoHud; Noita stopped
launching. The newer hypothesis is that a plain pass-through shell may work
and expose the game AppID at this point. We must establish both facts instead
of assuming either.

The *only* functional change on this branch is setting
`STEAM_GAME_LAUNCH_SHELL` to a generated Nix store script. The script:

- logs only `SteamAppId`, `STEAM_COMPAT_APP_ID`, argument count and the first
  argument to `~/.local/state/helix/steam-launch-probe.log`; no command lines,
  paths, credentials or full environment are recorded.
- executes `/bin/sh "$@"` verbatim. It does not wrap in MangoHud, does not
  change `LD_PRELOAD` or `LD_LIBRARY_PATH`, and does not change any Steam
  launch option.

**Not a fix** for OpenGL logging. A passing identity experiment would
qualify only the pass-through shell mechanism. The next step, if justified,
would study where a game-specific MangoHud wrapper can be inserted *inside*
the Proton/pressure-vessel boundary without affecting other games.

The third-party reverse-engineering account of Steam's shell contract claims
it calls `$STEAM_GAME_LAUNCH_SHELL -c "<command>"`. Treat this as a
**hypothesis to test on this particular Steam build**.

## Live test (explicitly owner-operated)

Prerequisites:

- Confirm the known-good generation (75 was the recovery generation on
  27 November) is available and bootable.
- This is an experimental branch; do not run `helix-update` on it.
- Fully exit Steam so no old Steam process retains the previous environment.

After checking out the experimental branch (prefer a separate worktree),
run the regular validation and **only after choosing to activate**:

```sh
./scripts/dev-shell.sh --run './scripts/check.sh'
./scripts/rebuild.sh test
```

Restart Steam, launch Noita with **empty** Steam launch options and confirm
that the actual game window appears and gameplay works. Also launch a
previously working Vulkan title such as Space Marine 2.

Check the probe output:

```sh
tail -n 20 ~/.local/state/helix/steam-launch-probe.log
```

Expected *shape* (not an assertion about actual Steam behaviour):
`appid=881100 compat_id=... argc=2 first=-c`.
No log, mismatched AppID, missing window, or altered game behaviour are all
valuable diagnostic findings. Stop and inspect before changing the wrapper.

## Restore

The test activation does **not** select a new boot default. Booting the
previously selected known-good generation is the simplest reset; restart
Steam completely after any switch.

From a functioning terminal, inspect the generations first:

```sh
sudo nix-env --profile /nix/var/nix/profiles/system --list-generations
```

If the system profile still points at the known-good generation, restore
its running services without changing the boot selection:

```sh
sudo /nix/var/nix/profiles/system/bin/switch-to-configuration switch
```

Reboot if the Steam runtime remains contaminated by process state.
Do not run an indiscriminate rollback without verifying the target.

## Promotion gate

A passing identity test does **not** justify merging this branch. It is
only the first stage. No automatic OpenGL claim exists until a further
candidate records a new Noita session without its manual launch option
and without disrupting existing Vulkan games.
