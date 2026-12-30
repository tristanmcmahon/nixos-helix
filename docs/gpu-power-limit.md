# GPU power limit

`services/gpu-power-limit.nix` (`helix.gpuPowerLimit`) lets the owner's session
change the RTX 5080's board power limit without a password, so unattended work
(the power profile, the environment governor) can lower it and put it back.

## Interface

    systemctl start helix-gpu-power-limit@300.service       # set 300 W
    systemctl start helix-gpu-power-limit@default.service   # the card's own default (360 W)

- The instance is a three-digit whole number of watts in `minWatts`..`maxWatts`
  (250..360 by default) or `default`. Anything else, including a missing
  argument or a card that reports no usable default, exits 2 without
  calling `nvidia-smi -pl`.
- Root oneshot, `RemainAfterExit=no`; it runs `nvidia-smi -i 0 -pl N`.
- polkit lets the owner user **start** these instances only. The rule checks
  the user, not the seat, so the owner's SSH sessions can use it too, which
  is what unattended use needs.
- No state file: the current limit is `nvidia-smi --query-gpu=power.limit`.
  The limit is volatile: every boot restores the card default, and it may also
  reset after suspend/resume (Helix runs no NVIDIA persistence daemon).
  Unattended users should re-read `power.limit` rather than assume it held.

## Why the range stops at 360 W

The board allows 450 W, but nothing unattended should raise power above the
card's default. Raising it is a manual `sudo nvidia-smi -pl` decision.

## Rollback

Set `helix.gpuPowerLimit.enable = false;` in `configuration.nix`, or start
`helix-gpu-power-limit@default.service` to undo a lowered limit at once.
