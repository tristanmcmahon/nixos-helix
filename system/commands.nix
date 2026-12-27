{
  config,
  lib,
  pkgs,
  ...
}:

let
  health = config.helix.health;
  helixHealth = pkgs.writeShellApplication {
    name = "helix-health";
    runtimeInputs = with pkgs; [
      coreutils
      gnugrep
      gnused
      gawk
      nix
      procps
      systemd
      util-linux
      openclaw
    ];
    # Each feature registers its own units, so disabling a feature also drops
    # it from the health gate.
    text = ''
      critical_units=(${lib.escapeShellArgs health.criticalUnits})
      critical_user_units=(${lib.escapeShellArgs health.criticalUserUnits})
    ''
    + builtins.readFile ../scripts/helix-health.sh;
  };
  helixUpdate = pkgs.writeShellApplication {
    name = "helix-update";
    runtimeInputs = with pkgs; [
      coreutils
      deadnix
      gawk
      git
      nix
      nix-output-monitor
      nixfmt
      nvd
      shellcheck
      statix
    ];
    text = ''
      helix_checkout=${lib.escapeShellArg (import ../config/helix.nix).checkout}
    ''
    + builtins.readFile ../scripts/helix-update.sh;
  };
  helixDeployIsolated = pkgs.writeShellApplication {
    name = "helix-deploy-isolated";
    runtimeInputs = with pkgs; [
      coreutils
      deadnix
      diffutils
      findutils
      gawk
      git
      nix
      nix-output-monitor
      nixfmt
      nvd
      shellcheck
      statix
      systemd
      util-linux
    ];
    text = ''
      helix_checkout=${lib.escapeShellArg (import ../config/helix.nix).checkout}
    ''
    + builtins.readFile ../scripts/helix-deploy-isolated.sh;
  };
in
{
  options.helix.health = {
    criticalUnits = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "System units that helix-health --check requires to be active.";
    };
    criticalUserUnits = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "User units that helix-health --check requires in a user session.";
    };
  };

  config.environment.systemPackages = [
    helixHealth
    helixUpdate
    helixDeployIsolated
    # Unprivileged sandboxing used across the Ham tooling (hamComp smoke, hamCade,
    # dev shells). System-wide so every service and shell resolves the same
    # /nix/store bwrap rather than depending on an incidental PATH entry.
    pkgs.bubblewrap
  ];
}
