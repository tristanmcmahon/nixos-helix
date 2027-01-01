{
  config,
  lib,
  pkgs,
  ...
}:

# Lets the owner's session change the NVIDIA board power limit without a
# password, within a fixed range, so that the power-limit profile
# (helix-gpu-power-profile) can run unattended. Setting a power limit is a root
# operation; rather than a sudo rule, a root template unit does the one bounded
# thing and polkit lets the owner start instances of it and nothing else.
#
# The limit is volatile: the driver restores its default at every boot (and
# possibly after suspend/resume, as no persistence daemon runs), and
# `helix-gpu-power-limit@default` restores it at any time.

let
  helix = import ../config/helix.nix;
  cfg = config.helix.gpuPowerLimit;
  nvidiaSmi = "${config.hardware.nvidia.package.bin}/bin/nvidia-smi";

  setLimit = pkgs.writeShellApplication {
    name = "helix-gpu-power-limit-set";
    runtimeInputs = [ pkgs.coreutils ];
    text = ''
      arg="''${1:-}"
      want="$arg"
      if [ "$want" = default ]; then
        # The board's own default (360 W on the RTX 5080 Gaming OC), read from
        # the card so that a different card or BIOS is never given ours.
        want="$(${nvidiaSmi} -i 0 --query-gpu=power.default_limit --format=csv,noheader,nounits | head -n 1)"
        want="''${want%%.*}"
        case "$want" in
          [0-9][0-9][0-9]) ;;
          *)
            echo "helix-gpu-power-limit: the card reported no usable default limit ('$want')" >&2
            exit 2
            ;;
        esac
      fi
      # Exactly three ASCII digits, so the shell's arithmetic cannot overflow
      # or read a leading-zero form; then the range, tested in the positive
      # sense so that a test error refuses instead of falling through.
      case "$want" in
        [0-9][0-9][0-9]) ;;
        *)
          echo "helix-gpu-power-limit: '$arg' is not a three-digit number of watts or 'default'" >&2
          exit 2
          ;;
      esac
      if ! { [ "$want" -ge ${toString cfg.minWatts} ] && [ "$want" -le ${toString cfg.maxWatts} ]; }; then
        echo "helix-gpu-power-limit: $want W is outside ${toString cfg.minWatts}-${toString cfg.maxWatts} W" >&2
        exit 2
      fi
      ${nvidiaSmi} -i 0 -pl "$want"
    '';
  };
in
{
  options.helix.gpuPowerLimit = {
    enable = lib.mkEnableOption "owner-settable NVIDIA power limit (helix-gpu-power-limit@<watts>.service)";

    minWatts = lib.mkOption {
      type = lib.types.ints.positive;
      default = 250;
      description = "Lowest limit the owner may set; the RTX 5080's own minimum is 250 W.";
    };

    maxWatts = lib.mkOption {
      type = lib.types.ints.positive;
      default = 360;
      description = ''
        Highest limit the owner may set. The board allows 450 W, but nothing
        unattended should raise power above the card's default.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = builtins.elem "nvidia" config.services.xserver.videoDrivers;
        message = "helix.gpuPowerLimit needs the NVIDIA driver.";
      }
      {
        assertion = cfg.minWatts <= cfg.maxWatts;
        message = "helix.gpuPowerLimit.minWatts must not exceed maxWatts.";
      }
      {
        # The polkit rule and the script accept exactly three digits.
        assertion = cfg.minWatts >= 100 && cfg.maxWatts <= 999;
        message = "helix.gpuPowerLimit limits must be three-digit wattages (100-999).";
      }
    ];

    systemd.services."helix-gpu-power-limit@" = {
      description = "Set the NVIDIA power limit (%i)";
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = false;
        ExecStart = "${setLimit}/bin/helix-gpu-power-limit-set %i";
        # nvidia-smi needs the device nodes and nothing else of the system.
        ProtectHome = true;
        ProtectSystem = "strict";
        PrivateNetwork = true;
        NoNewPrivileges = true;
      };
    };

    # The owner may start instances whose names are a three-digit wattage or
    # "default"; the script itself enforces the range. No other unit or verb.
    security.polkit.extraConfig = ''
      polkit.addRule(function(action, subject) {
        if (action.id == "org.freedesktop.systemd1.manage-units" && subject.user == "${helix.user}") {
          var unit = action.lookup("unit");
          var verb = action.lookup("verb");
          if (unit && /^helix-gpu-power-limit@(default|[0-9]{3})\.service$/.test(unit) && verb == "start") {
            return polkit.Result.YES;
          }
        }
      });
    '';
  };
}
