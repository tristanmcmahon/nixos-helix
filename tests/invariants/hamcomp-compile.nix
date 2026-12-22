context:
let
  inherit (context) config lib;
  enabled =
    (import <nixpkgs/nixos> {
      configuration = {
        imports = [ ../../configuration.nix ];
        helix.hamcomp.compile = {
          enable = true;
          timer.enable = true;
        };
      };
    }).config;
  service = enabled.systemd.services.hamcomp-compile;
  unit = service.serviceConfig;
  timer = enabled.systemd.timers.hamcomp-compile.timerConfig;
  messages = map (a: a.message) enabled.assertions;
in
# Off unless the owner enables it (charter hamComp/C11).
assert !config.helix.hamcomp.compile.enable;
assert !(builtins.hasAttr "hamcomp-compile" config.systemd.services);
assert !(builtins.hasAttr "hamcomp-compile" config.systemd.timers);
# Only under the gaming arbiter: a root admission check and the inhibitor path
# gate every start; enabling without the arbiter does not evaluate.
assert lib.hasPrefix "+" unit.ExecCondition;
assert lib.hasSuffix "/bin/helix-resources admit" unit.ExecCondition;
assert service.unitConfig.ConditionPathExists == "!/run/helix-resources/gaming";
assert builtins.any (lib.hasInfix "gaming arbiter") messages;
assert builtins.any (lib.hasInfix "compile-pending") messages;
# The command builds and never publishes; deferral (exit 2) is not a failure.
assert lib.hasInfix "/bin/hamcomp compile-pending --max-games 1 --max-seconds 10800" unit.ExecStart;
assert !(lib.hasInfix "accept" unit.ExecStart);
assert unit.SuccessExitStatus == 2;
assert unit.User == "tristan";
assert unit.KillMode == "mixed";
# Hard memory cap, no swap, oomd kills it first under pressure.
assert unit.MemoryMax == "8G";
assert unit.MemorySwapMax == "0";
assert unit.ManagedOOMMemoryPressure == "kill";
# Idle CPU and IO priority.
assert unit.CPUWeight == "idle";
assert unit.CPUSchedulingPolicy == "idle";
assert unit.Nice == 19;
assert unit.IOSchedulingClass == "idle";
# Nix-route builds: one job, bounded threads, at the daemon's idle CPU policy.
assert lib.hasSuffix "-hamcomp-compile-nix.conf" service.environment.NIX_USER_CONF_FILES;
assert enabled.helix.hamcomp.compile.cores == 4;
assert enabled.nix.daemonCPUSchedPolicy == "idle";
# Hourly while idle.
assert timer.OnUnitInactiveSec == "1h";
assert timer.Unit == "hamcomp-compile.service";
true
