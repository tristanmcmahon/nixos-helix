context:
let
  inherit (context) config lib;
  helix = import ../../config/helix.nix;
  cfg = config.helix.environmentShadow;
  unit = config.systemd.services.helix-environment-shadow;
  sc = unit.serviceConfig;
  exec = sc.ExecStart;
  name = "helix-environment-shadow.service";
  # Every other unit: none may require, want, bind to or be part of the logger.
  others = lib.filterAttrs (n: _: n != "helix-environment-shadow") config.systemd.services;
  dependsOnLogger =
    _: s:
    lib.any (field: builtins.elem name (s.${field} or [ ])) [
      "requires"
      "wants"
      "bindsTo"
      "requisite"
      "partOf"
      "upholds"
    ];
in
# Owner decision 2027-01-01 (item 4): read-only background shadow logging, one
# switch to disable, bounded retention, failure isolation, no actuation.
assert cfg.enable;
# It can only run the shadow watcher, never the knob or anything that applies.
assert lib.hasInfix " watch --shadow " exec;
assert lib.hasInfix "--log /var/lib/helix-environment-shadow/shadow.jsonl" exec;
assert
  !(lib.hasInfix "knob" exec) && !(lib.hasInfix "--apply" exec) && !(lib.hasInfix "systemctl" exec);
# Not the owner (whom polkit lets start helix-gpu-power-limit@) and not root.
assert sc.User == "helix-env-shadow" && sc.User != helix.user && sc.User != "root";
assert config.users.users.helix-env-shadow.isSystemUser;
assert sc.NoNewPrivileges && sc.CapabilityBoundingSet == "" && sc.AmbientCapabilities == "";
# Read-only file system except its own state directory; no home, no kernel tunables (hwmon stays read-only).
assert sc.ProtectSystem == "strict" && sc.ProtectHome == true && sc.ProtectKernelTunables;
assert sc.StateDirectory == "helix-environment-shadow";
assert !(sc ? ReadWritePaths);
assert sc.DevicePolicy == "closed";
assert builtins.elem "~@privileged" sc.SystemCallFilter;
assert
  sc.DeviceAllow == [
    "char-nvidiactl rw"
    "char-nvidia rw"
  ];
assert sc.IPAddressDeny == "any" && sc.IPAddressAllow == "localhost";
# Low overhead: idle priority and hard quotas.
assert sc.Nice == 19 && sc.CPUSchedulingPolicy == "idle" && sc.IOSchedulingClass == "idle";
assert sc.CPUQuota == "10%" && sc.MemoryMax == "192M";
# Failure isolation: a failing logger stops after a capped number of restarts, and nothing depends on it.
assert sc.Restart == "on-failure";
assert unit.unitConfig.StartLimitBurst == 5 && unit.unitConfig.StartLimitIntervalSec == 3600;
assert lib.filterAttrs dependsOnLogger others == { };
# Bounded retention: size and age caps reach the logger.
assert
  lib.hasInfix "--keep ${toString cfg.keep}" exec
  && lib.hasInfix "--max-age-days ${toString cfg.maxAgeDays}" exec;
assert (cfg.keep + 1) * cfg.maxBytes <= 64 * 1024 * 1024;
true
