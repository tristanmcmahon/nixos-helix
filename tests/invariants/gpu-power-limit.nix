context:
let
  inherit (context) config lib;
  cfg = config.helix.gpuPowerLimit;
  unit = config.systemd.services."helix-gpu-power-limit@";
  rules = config.security.polkit.extraConfig;
  # The one polkit.addRule block that names this unit.
  rule = lib.head (
    builtins.filter (lib.hasInfix "helix-gpu-power-limit") (lib.splitString "polkit.addRule" rules)
  );
in
# Nothing unattended may raise board power above the card's 360 W default,
# and nothing may go below the RTX 5080's 250 W floor.
assert cfg.enable;
assert cfg.minWatts == 250;
assert cfg.maxWatts == 360;
assert unit.serviceConfig.Type == "oneshot";
assert unit.serviceConfig.RemainAfterExit == false;
# polkit: the owner may only START instances named a three-digit wattage or
# "default"; never stop, restart, enable or edit any unit through this rule.
assert lib.hasInfix ''subject.user == "${(import ../../config/helix.nix).user}"'' rule;
assert lib.hasInfix ''/^helix-gpu-power-limit@(default|[0-9]{3})\.service$/'' rule;
assert lib.hasInfix ''verb == "start"'' rule;
assert !(lib.hasInfix "||" rule);
assert !(lib.hasInfix "stop" rule) && !(lib.hasInfix "restart" rule);
true
