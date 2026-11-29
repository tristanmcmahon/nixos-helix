# Experiment: Noita-only automatic MangoHud through Steam shell

## Hypothesis and evidence

The pass-through probe from draft PR #147 was tested on Helix:
Steam invokes `STEAM_GAME_LAUNCH_SHELL` with exactly one argument containing
the complete command string for Noita (Steam AppID 881100). The corrected
`exec /bin/sh -c "$1"` launched Noita visibly. Tekken also ran with
MangoHud under the pass-through probe. A fresh Tekken capture still
needs checking separately.

This draft branch makes **one isolated change**: for that observed single
argument and `SteamAppId=881100`, run

```sh
mangohud /bin/sh -c "$1"
```

Other AppIDs and argument shapes retain the tested pass-through. No
Steam-wide `LD_PRELOAD`, no library path overrides, no game preference
edits and no change to the Vulkan auto-capture configuration.

The user's manual Noita Steam option `mangohud %command%` succeeded
previously, but that does not prove this hook produces a functioning
Noita overlay. **This is experimental and is not qualified for merge.**

## Test on Helix

- Keep the known-good NixOS generation 75 bootable. `test` does not
  select the new boot generation.
- Make sure Noita's per-game Steam launch options are **empty**.
- Fetch the branch to the experimental worktree; inspect `git status`
  before switching. Do not use routine `helix-update` for experiments.
- Validate and test-activate only by deliberate choice:

```sh
git fetch origin
git status --short
git switch --detach origin/experiment/noita-mangohud-game-shell
./scripts/dev-shell.sh --run './scripts/check.sh'
./scripts/rebuild.sh test
```

Fully exit Steam and restart it, then:

1. Launch Noita, confirm a visible working window and some gameplay.
2. Play for more than five seconds; verify a new Noita CSV using
   `helix-game-benchmarks history --limit 5` and/or `ls -lt`
   in `~/.local/state/helix/game-benchmarks`.
3. Launch Tekken 7 with no manual MangoHud option, confirm a working
   game and new benchmark CSV. Distinguish overlay presence from actual
   background logging.
4. Inspect the latest single-line probe entries:
   `tail -n 5 ~/.local/state/helix/steam-launch-probe.log`.
   The probe intentionally records no command lines.

If Noita does not launch, do not stack another change. Capture the
observed process/log evidence first; reboot back to generation 75
when ready to end the experiment. The static checks and CI only prove
that configuration and assertions evaluate, **not** game behaviour.

## Promotion criteria

No merge until the owner confirms live Noita window/gameplay and a
fresh automatic Noita CSV without manual launch options, plus no
regression in Tekken's launch and Vulkan session capture.
