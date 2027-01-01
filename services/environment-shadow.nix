{
  config,
  lib,
  pkgs,
  ...
}:

# Background shadow logging for the environment governor (hamLife #831; owner
# decision 2027-01-01, item 4; docs/environment-governor.md). It runs
# `helix-environment watch --shadow --log` and does nothing else: it records
# telemetry, use class, temperatures, fan behaviour (RPM proxies, never dB),
# GPU operating state, power and the shadow engine's proposed decisions, so
# that autonomous operation can later be judged against real use
# (`helix-environment shadow-report --log /var/lib/helix-environment-shadow/shadow.jsonl`).
#
# No actuation is reachable from it: it runs as its own unprivileged system
# user, which polkit never lets start the GPU power-limit unit (that rule names
# the owner only), with no capabilities, no new privileges and a read-only
# file system except its state directory, so it can neither set a GPU limit
# (root-only in NVML) nor write hwmon. Its ExecStart can only run `watch`.
# Nothing depends on it; disabling it is `helix.environmentShadow.enable = false`.

let
  helix = import ../config/helix.nix;
  cfg = config.helix.environmentShadow;
  stateDirectory = "helix-environment-shadow";
  commissioningReport = "/run/helix-environment-shadow-inputs/fan-commissioning.json";
in
{
  options.helix.environmentShadow = {
    enable = lib.mkEnableOption "background shadow logging for the environment governor (read-only; never actuates)";

    interval = lib.mkOption {
      type = lib.types.ints.between 5 300;
      default = 15;
      description = ''
        Seconds between samples outside games. Fan and GPU thermal changes
        settle over tens of seconds, and the engine needs three consecutive
        binding samples before it would act, so 15 s resolves a 45 s decision
        while costing one nvidia-smi query and a 0.25 s /proc/stat window.
      '';
    };

    gamingInterval = lib.mkOption {
      type = lib.types.ints.between 5 600;
      default = 30;
      description = ''
        Seconds between samples while a game holds the arbiter. Play is the
        evidence that matters most, so sampling continues, but less often:
        each nvidia-smi call initialises NVML, and the logger already runs at
        idle CPU and I/O priority.
      '';
    };

    maxBytes = lib.mkOption {
      type = lib.types.ints.positive;
      default = 4 * 1024 * 1024;
      description = "Rotate the log when it reaches this size.";
    };

    keep = lib.mkOption {
      type = lib.types.ints.between 1 64;
      default = 15;
      description = "Rotated generations kept; total size is at most (keep + 1) * maxBytes plus one record (64 MiB by default).";
    };

    maxAgeDays = lib.mkOption {
      type = lib.types.ints.between 1 365;
      default = 30;
      description = "Rotated generations older than this are deleted.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = builtins.elem "nvidia" config.services.xserver.videoDrivers;
        message = "helix.environmentShadow reads the NVIDIA GPU through nvidia-smi.";
      }
    ];

    users.groups.helix-env-shadow = { };
    users.users.helix-env-shadow = {
      isSystemUser = true;
      group = "helix-env-shadow";
      description = "Helix environment shadow logger (read-only)";
    };

    systemd.services.helix-environment-shadow = {
      description = "Helix environment shadow logger (read-only; never actuates)";
      wantedBy = [ "multi-user.target" ];
      # loginctl and systemctl is-active (read-only D-Bus queries), nvidia-smi queries.
      path = [
        pkgs.systemd
        config.hardware.nvidia.package.bin
      ];
      environment = {
        HOME = "/var/lib/${stateDirectory}";
        XDG_STATE_HOME = "/var/lib/${stateDirectory}/xdg-state";
        XDG_CONFIG_HOME = "/var/lib/${stateDirectory}/xdg-config";
        HELIX_ENV_COMMISSIONING_REPORT = commissioningReport;
      };
      unitConfig = {
        # A logger that keeps failing stops after five tries an hour instead of looping.
        StartLimitIntervalSec = 3600;
        StartLimitBurst = 5;
      };
      serviceConfig = {
        Type = "simple";
        ExecStart = lib.concatStringsSep " " [
          "${pkgs.python3}/bin/python3"
          "${../scripts/helix-environment.py}"
          "watch --shadow --profile adaptive"
          "--log /var/lib/${stateDirectory}/shadow.jsonl"
          "--interval ${toString cfg.interval}"
          "--gaming-interval ${toString cfg.gamingInterval}"
          "--max-bytes ${toString cfg.maxBytes}"
          "--keep ${toString cfg.keep}"
          "--max-age-days ${toString cfg.maxAgeDays}"
          "--session-user ${helix.user}"
        ];
        # The per-sample summary line would only grow the journal; errors still go to it.
        StandardOutput = "null";
        StandardError = "journal";
        Restart = "on-failure";
        RestartSec = 30;

        User = "helix-env-shadow";
        Group = "helix-env-shadow";
        StateDirectory = stateDirectory;
        StateDirectoryMode = "0755";
        # Logs are world-readable so the owner can run shadow-report; they hold no secrets.
        UMask = "0022";
        # The owner's fan commissioning report, read-only, for fan identity (absent is fine).
        BindReadOnlyPaths = [
          "-/home/${helix.user}/.local/state/helix/fan-commissioning.json:${commissioningReport}"
        ];

        Nice = 19;
        CPUSchedulingPolicy = "idle";
        IOSchedulingClass = "idle";
        CPUQuota = "10%";
        MemoryHigh = "128M";
        MemoryMax = "192M";
        TasksMax = 32;

        NoNewPrivileges = true;
        CapabilityBoundingSet = "";
        AmbientCapabilities = "";
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectKernelLogs = true;
        ProtectControlGroups = true;
        ProtectClock = true;
        ProtectHostname = true;
        RestrictNamespaces = true;
        RestrictRealtime = true;
        RestrictSUIDSGID = true;
        LockPersonality = true;
        SystemCallArchitectures = "native";
        SystemCallFilter = [
          "@system-service"
          "~@privileged"
        ];
        # An unexpected privileged call fails inside that provider instead of killing the logger.
        SystemCallErrorNumber = "EPERM";
        # nvidia-smi needs the NVIDIA control and GPU nodes and nothing else.
        DevicePolicy = "closed";
        DeviceAllow = [
          "char-nvidiactl rw"
          "char-nvidia rw"
        ];
        # Loopback only: the local Netdata child and CoolerControl's credential-free handshake.
        RestrictAddressFamilies = [
          "AF_UNIX"
          "AF_INET"
          "AF_INET6"
        ];
        IPAddressDeny = "any";
        IPAddressAllow = "localhost";
      };
    };
  };
}
