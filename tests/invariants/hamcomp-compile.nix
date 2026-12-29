context:
let
  inherit (context) config lib;
  # The production configuration with the compile unit enabled and the given
  # prerequisites forced; `command` stands in for the vendored snapshot.
  withCompile =
    {
      enable ? true,
      resources ? true,
      workspace ? true,
      command ? true,
    }:
    (import <nixpkgs/nixos> {
      configuration =
        { lib, ... }:
        {
          imports = [ ../../configuration.nix ];
          helix = {
            hamcomp = {
              compile = {
                enable = lib.mkForce enable;
                timer.enable = lib.mkForce true;
                commandAvailable = lib.mkForce command;
              };
              workspace.enable = lib.mkForce workspace;
            };
            resources.enable = lib.mkForce resources;
          };
        };
    }).config;
  enabled = withCompile { };
  disabled = withCompile { enable = false; };
  # Messages of the compile module's assertions that do not hold.
  refused =
    cfg:
    map (a: a.message) (
      builtins.filter (a: !a.assertion && lib.hasPrefix "helix.hamcomp.compile" a.message) cfg.assertions
      ++ builtins.filter (a: !a.assertion && lib.hasPrefix "vendor/hamcomp" a.message) cfg.assertions
    );
  refusedFor = prerequisites: refused (withCompile prerequisites);
  names = needle: messages: builtins.any (lib.hasInfix needle) messages;
  service = enabled.systemd.services.hamcomp-compile;
  unit = service.serviceConfig;
  timer = enabled.systemd.timers.hamcomp-compile.timerConfig;
in
# The owner enabled the service (charter hamComp/C11; "turn on the compile
# timer", 2026-12-22) and, after the attended first run, the timer (hamLife#700).
assert config.helix.hamcomp.compile.enable;
assert builtins.hasAttr "hamcomp-compile" config.systemd.services;
assert config.helix.hamcomp.compile.timer.enable;
assert builtins.hasAttr "hamcomp-compile" config.systemd.timers;
# Production satisfies every prerequisite: the arbiter, the workspace and the
# vendored command, so none of the module's assertions refuses.
assert config.helix.resources.enable && config.helix.hamcomp.workspace.enable;
assert config.helix.hamcomp.compile.commandAvailable;
assert refused config == [ ];
# The arbiter stops compiles on gaming; with the Helix CI platform on, the
# CI slice is preempted too (--preempt-slice follows --compile).
assert lib.hasInfix " --compile"
  config.systemd.services.helix-resource-arbiter.serviceConfig.ExecStart;
# Only under the gaming arbiter: a root admission check and the inhibitor path
# gate every start; enabling without the arbiter does not evaluate.
# The Helix CI platform, when on, appends its compile gate after this one.
assert lib.hasPrefix "+" (builtins.head (lib.toList unit.ExecCondition));
assert lib.hasSuffix "/bin/helix-resources admit" (builtins.head (lib.toList unit.ExecCondition));
assert service.unitConfig.ConditionPathExists == "!/run/helix-resources/gaming";
# Fail closed: each missing prerequisite alone makes evaluation refuse, and with
# all of them present nothing in this module refuses (so the checks are not vacuous).
assert refused enabled == [ ];
assert names "gaming arbiter" (refusedFor {
  resources = false;
});
assert names "workspace" (refusedFor {
  workspace = false;
});
assert names "compile-pending" (refusedFor {
  command = false;
});
# The vendored snapshot decides the default.
assert
  config.helix.hamcomp.compile.commandAvailable
  == lib.hasInfix ''"compile-pending"'' (builtins.readFile ../../vendor/hamcomp/hamcomp/cli.py);
# Strict pause: with the unit enabled the arbiter stops it when a game starts;
# disabled, the arbiter leaves it alone and nothing is installed.
assert lib.hasInfix " --compile"
  enabled.systemd.services.helix-resource-arbiter.serviceConfig.ExecStart;
assert
  !(lib.hasInfix "--compile" disabled.systemd.services.helix-resource-arbiter.serviceConfig.ExecStart);
assert !(builtins.hasAttr "hamcomp-compile" disabled.systemd.services);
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
# Idle CPU priority (IO priority is not claimed: NVMe uses the none scheduler).
assert unit.CPUWeight == "idle";
assert unit.CPUSchedulingPolicy == "idle";
assert unit.Nice == 19;
# What still reaches nix-daemon: one job, bounded threads, at its idle CPU policy.
assert lib.hasSuffix "-hamcomp-compile-nix.conf" service.environment.NIX_USER_CONF_FILES;
assert enabled.helix.hamcomp.compile.cores == 4;
assert enabled.nix.daemonCPUSchedPolicy == "idle";
# Hourly while idle.
# Monotonic, so suspended time doesn't count and no tick fires on wake; a start
# skipped by the gaming Condition still re-arms it (checked on systemd 262).
assert timer.OnBootSec == "30min";
assert timer.OnUnitInactiveSec == "1h";
assert timer.Unit == "hamcomp-compile.service";
true
