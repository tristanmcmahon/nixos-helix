# Steam launch-shell pass-through probe (unqualified experiment)

## Purpose

The first live experiment in draft PR #147 **failed** to launch Noita, and
the probe identified the exact interface mismatch:

```text
appid=881100 compat_id=881100 argc=1 first=/home/.../steam-launch-wrapper -- ... /Noita/noita.exe
```

Steam passes one argument containing the **whole shell command**, not the
expected `-c COMMAND` argument pair. The first probe did
`exec /bin/sh "$@"`, which made `/bin/sh` interpret the whole command
as a script filename. That is a concrete explanation for this failed
probe; it is not evidence that MangoHud or Proton failed. The first probe
also logged the entire command despite claiming to avoid recording paths.
That diagnostic mistake is corrected.

The revised probe does **not** enable new OpenGL instrumentation. It:

- Records only `SteamAppId`, `STEAM_COMPAT_APP_ID`, argument count, and
  argument *shape* (no launch command, arguments, paths or environment).
- For the observed single-command-string form, executes
  `/bin/sh -c "$1"` so the shell interprets it as command text.
- For other forms, passes the argument array through to `/bin/sh "$@"`.
- Does not preload MangoHud, change `LD_PRELOAD`, change
  `LD_LIBRARY_PATH`, or modify per-game launch options.

The pass-through is still **unqualified**. The fact that a shell command
will parse in isolation is not proof that Steam, pressure-vessel and Proton
will launch the game on the actual workstation.

## Next live test (owner-operated)

Keep the bootable known-good NixOS generation 75 available. Fetch the
updated draft branch into the separate worktree used for testing. If the
worktree is detached at an old commit and has no local changes:

```sh
git fetch origin
git status --short
git switch --detach origin/experiment/steam-shell-identity-probe
```

Then only when deliberately choosing to activate this experiment:

```sh
./scripts/dev-shell.sh --run './scripts/check.sh'
./scripts/rebuild.sh test
```

Fully quit and restart Steam. Test Noita with empty launch options and
verify that its window appears and gameplay works. Also test an existing
Vulkan title (such as Space Marine 2).

```sh
tail -n 20 ~/.local/state/helix/steam-launch-probe.log
```

The new lines should have `argc=1 mode=command-string` for Noita.
Old lines containing `first=...` came from the failed first probe.
Do not confuse the new CI run with a successful real-game test.

If there is no new entry, or Noita does not open visibly, stop and
inspect the observed process state before another change.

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

A passing pass-through test does **not** justify merging this branch. It is
only the first stage. No automatic OpenGL claim exists until a further
candidate records a new Noita session without its manual launch option
and without disrupting existing Vulkan games.
