{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.helix.resources;
  helix = import ../config/helix.nix;
  arbiter = pkgs.writeShellApplication {
    name = "helix-resources";
    runtimeInputs = [
      pkgs.python3
      pkgs.systemd
    ];
    text = ''
      exec python3 ${../scripts/helix-resources.py} "$@"
    '';
  };
  game = pkgs.writeShellApplication {
    name = "helix-game";
    text = ''
      exec ${arbiter}/bin/helix-resources game "$@"
    '';
  };
in
{
  options.helix.resources = {
    enable = lib.mkEnableOption "qualified gaming-first local inference arbitration";
    command = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      default = "${arbiter}/bin/helix-resources";
      description = "Store-backed admission and status command for Helix services.";
    };
    preemptibleSlices = lib.mkOption {
      type = lib.types.listOf (lib.types.strMatching "[A-Za-z0-9][A-Za-z0-9_-]*\\.slice");
      default = [ ];
      example = [ "helix-ci.slice" ];
      description = ''
        Slices the arbiter stops, without waiting, the moment gaming is
        detected (before the Ollama drain), passed as --preempt-slice. Every
        unit in them is stopped. Their units should also carry
        ConditionPathExists=!/run/helix-resources/gaming so nothing restarts
        them while the owner plays. Empty leaves the arbiter's command line
        exactly as before.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = config.helix.localLlm.enable;
        message = "Resource arbitration currently requires Helix local inference.";
      }
    ];

    environment.systemPackages = [
      arbiter
      game
    ];

    helix.health.criticalUnits = [ "helix-resource-arbiter.service" ];

    systemd = {
      # The owner may hold a shared lock; only the root arbiter can publish
      # status, replace the lease inode or inhibit Ollama.
      tmpfiles.rules = [
        "d /run/helix-resources 0755 root root -"
        "f /run/helix-resources/lease 0640 root ${helix.group} -"
        # Advisory mutex between local-inference clients (hamLife qualification and engineering, hamComp discovery). A separate file so
        # the gaming lease above is untouched. flock(2) needs only a readable descriptor, so it is read-only for everyone but root
        # (no one can truncate it); any reader can still hold it, which can only starve inference, never gaming or the arbiter.
        "f /run/helix-resources/inference 0644 root root -"
      ];

      services = {
        helix-resource-arbiter = {
          description = "Helix foreground GPU resource authority";
          wantedBy = [ "multi-user.target" ];
          after = [
            "systemd-tmpfiles-setup.service"
            "ollama.service"
          ];
          serviceConfig = {
            ExecStart = "${arbiter}/bin/helix-resources daemon --owner ${helix.user}${lib.optionalString config.helix.hamcomp.discovery.enable " --worker"}${
              lib.optionalString (config.helix.hamcomp.compile.enable or false) " --compile"
            }${lib.concatMapStrings (name: " --preempt-slice ${name}") cfg.preemptibleSlices}";
            Restart = "always";
            RestartSec = 1;
          };
        };

        # Stop the server rather than freeze its process: freezing retains VRAM.
        # Prevent direct loopback clients or service start requests from reopening
        # it while the root-owned gaming inhibitor exists.
        ollama = {
          unitConfig.ConditionPathExists = "!/run/helix-resources/gaming";
          serviceConfig.TimeoutStopSec = "15s";
        };
      };
    };
  };
}
