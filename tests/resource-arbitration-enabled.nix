let
  # The shipped configuration enables arbitration; the disabled case is exercised explicitly.
  shipped = (import <nixpkgs/nixos> { configuration = ../configuration.nix; }).config;
  baseline =
    (import <nixpkgs/nixos> {
      configuration =
        { lib, ... }:
        {
          imports = [ ../configuration.nix ];
          helix.resources.enable = lib.mkForce false;
        };
    }).config;
  system = import <nixpkgs/nixos> {
    configuration = {
      imports = [ ../configuration.nix ];
      helix.resources.enable = true;
    };
  };
  inherit (system) config;
  lib = system.pkgs.lib;
in
assert shipped.helix.resources.enable;
assert !baseline.helix.resources.enable;
assert !(baseline.systemd.services ? helix-resource-arbiter);
assert config.helix.resources.enable;
assert builtins.elem "helix-resource-arbiter.service" config.helix.health.criticalUnits;
assert
  config.systemd.services.ollama.unitConfig.ConditionPathExists == "!/run/helix-resources/gaming";
assert
  config.systemd.services.hamcomp-discovery.unitConfig.ConditionPathExists
  == "!/run/helix-resources/gaming";
assert lib.hasInfix " --worker"
  config.systemd.services.helix-resource-arbiter.serviceConfig.ExecStart;
assert builtins.isString config.system.build.toplevel.drvPath;
true
