{
  config,
  lib,
  pkgs,
  ...
}:

# Helix CI, increment 4 (Operation Captive Power): GitHub in shadow mode.
# docs/helix-ci.md ("Shadow mode") describes the design.
#
# `helix.ci.shadow.enable` defaults to false; enabling it is the owner's
# activation (D3, D4). Shadow mode only reads GitHub and records locally:
# nothing is ever written to GitHub, and no token this module can mint has
# any write permission.
#
# Units:
#   helix-token-broker.socket/.service  the only holder of the App key
#                                    (LoadCredential=); mints read-only
#                                    installation tokens for its peers by uid
#   helix-ci-github-dirs.service     root: makes github/ and the poller's
#                                    queue/ and state/ in it
#   helix-ci-poll.service/.timer     lists eligible heads by repository id;
#                                    queues them (network: GitHub, DNS)
#   helix-ci-github-fetch@<id>       downloads one commit into the job's
#                                    spool/download (network: GitHub, DNS)
#   helix-ci-shadow.service/.timer   root, no network: runs the oldest queued
#                                    head through `helix-ci-submit --github`;
#                                    the existing no-network verifier and the
#                                    jailed VM path do the rest
let
  cfg = config.helix.ci.shadow;
  ci = config.helix.ci.package;
  python = pkgs.python312;
  stateRoot = "/var/lib/helix-ci";
  # Root-owned (review of #265, B1): the poller owns only queue/ and state/,
  # which it can fill but never rename or replace with a link.
  githubState = "${stateRoot}/github";
  queueDir = "${githubState}/queue";
  pollStateDir = "${githubState}/state";
  shadowDir = "${stateRoot}/shadow";
  brokerSocket = "/run/helix-token-broker.sock";
  scripts = pkgs.runCommand "helix-ci-shadow-scripts" { } ''
    mkdir -p "$out"
    for name in helix-ci-broker helix-ci-github helix-ci-shadow helix-ci-pack; do
      cp ${../scripts}/"$name".py "$out/$name.py"
    done
  '';
  enrolment = lib.mapAttrsToList (name: recipe: {
    inherit (recipe) repoId;
    recipe = name;
  }) ci.recipes;
  # Shadow mode: read only, three permissions, per peer user. The poller
  # reads the default-branch head (contents); the download re-checks a
  # head's eligibility itself (pull_requests) before fetching (review S1).
  peers = {
    helix-ci-poll = {
      contents = "read";
      metadata = "read";
      pull_requests = "read";
    };
    helix-ci-github = {
      contents = "read";
      metadata = "read";
      pull_requests = "read";
    };
  };
  brokerData = {
    app_id = cfg.appId;
    installation_id = cfg.installationId;
    repository_ids = map (item: item.repoId) enrolment;
    inherit peers;
  };
  githubData = {
    inherit brokerSocket enrolment queueDir;
    authors = cfg.authorIds;
    pollState = pollStateDir;
    doneDir = "${shadowDir}/done";
  };
  brokerConfig = pkgs.writeText "helix-ci-broker.json" (builtins.toJSON brokerData);
  githubConfig = pkgs.writeText "helix-ci-github.json" (builtins.toJSON githubData);
  shadowConfig = pkgs.writeText "helix-ci-shadow.json" (
    builtins.toJSON {
      inherit
        queueDir
        shadowDir
        githubState
        pollStateDir
        ;
      pollUser = "helix-ci-poll";
      recipes = "${ci.images.job}/recipes.json";
      submit = "${lib.head ci.commands}/bin/helix-ci-submit";
      inherit submitTimeoutSec;
    }
  );
  submitTimeoutSec = lib.foldl' lib.max 0 (builtins.attrValues ci.runtimeSeconds) + 1500;

  # Network units: public IPv4 only (GitHub has no IPv6). Names resolve
  # through nscd's Unix socket, so no resolver address is allowed (review
  # S3): without nscd, glibc's own DNS queries are denied and the unit fails
  # closed. Loopback, link-local, multicast, every private, shared, test and
  # reserved range, and all of IPv6 are denied.
  networkDeny = [
    "localhost"
    "link-local"
    "multicast"
    "0.0.0.0/8"
    "10.0.0.0/8"
    "100.64.0.0/10"
    "172.16.0.0/12"
    "192.168.0.0/16"
    "198.18.0.0/15"
    "240.0.0.0/4"
    "::/0"
  ];
  sandbox = {
    MemorySwapMax = "0";
    TasksMax = 32;
    CPUWeight = "idle";
    Nice = 19;
    LimitCORE = 0;
    ProtectSystem = "strict";
    ProtectHome = true;
    InaccessiblePaths = [
      "-/mnt"
      "-/media"
      "-/run/user"
    ];
    PrivateTmp = "disconnected";
    PrivateDevices = true;
    ProtectProc = "invisible";
    ProcSubset = "pid";
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectKernelLogs = true;
    ProtectControlGroups = true;
    ProtectClock = true;
    ProtectHostname = true;
    CapabilityBoundingSet = "";
    NoNewPrivileges = true;
    RestrictNamespaces = true;
    RestrictSUIDSGID = true;
    LockPersonality = true;
    MemoryDenyWriteExecute = true;
    SystemCallArchitectures = "native";
    SystemCallFilter = [ "@system-service" ];
    UMask = "0027";
    LogRateLimitIntervalSec = "30s";
    LogRateLimitBurst = 200;
  };
  networked = sandbox // {
    RestrictAddressFamilies = [
      "AF_UNIX"
      "AF_INET"
    ];
    IPAddressDeny = networkDeny;
  };
in
{
  options.helix.ci.shadow = {
    enable = lib.mkEnableOption "Helix CI shadow mode: read GitHub heads and record verdicts locally (increment 4; owner activation)";
    appId = lib.mkOption {
      type = lib.types.ints.positive;
      default = 6354178;
      description = "The Helix CI GitHub App's id (not secret).";
    };
    installationId = lib.mkOption {
      type = lib.types.ints.positive;
      default = 196324673;
      description = "The App's installation id (not secret).";
    };
    keyFile = lib.mkOption {
      type = lib.types.str;
      default = "/etc/helix-ci/app-key.pem";
      description = "The App's private key (root 0400); only the broker loads it, as a credential.";
    };
    authorIds = lib.mkOption {
      type = lib.types.listOf lib.types.ints.positive;
      default = [ 868634 ];
      description = "Numeric GitHub user ids whose pull requests are eligible.";
    };
    units = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      readOnly = true;
      internal = true;
      default = [
        "helix-token-broker"
        "helix-ci-github-dirs"
        "helix-ci-poll"
        "helix-ci-github-fetch@"
        "helix-ci-shadow"
      ];
      description = "The shadow-mode service names, for the invariants.";
    };
    package = lib.mkOption {
      type = lib.types.attrs;
      readOnly = true;
      internal = true;
      default = {
        inherit
          brokerData
          githubData
          brokerConfig
          githubConfig
          shadowConfig
          peers
          enrolment
          networkDeny
          ;
      };
      description = "Derived shadow-mode values, exposed for the invariants.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = config.helix.ci.enable;
        message = "helix.ci.shadow runs jobs through the Helix CI launcher (helix.ci.enable).";
      }
    ];

    users = {
      users = {
        helix-ci-broker = {
          isSystemUser = true;
          group = "helix-ci-broker";
          description = "Helix CI token broker";
        };
        helix-ci-poll = {
          isSystemUser = true;
          group = "helix-ci-poll";
          extraGroups = [ "helix-ci-peers" ];
          description = "Helix CI GitHub poller";
        };
        helix-ci-github = {
          isSystemUser = true;
          group = "helix-ci-github";
          extraGroups = [ "helix-ci-peers" ];
          description = "Helix CI GitHub download";
        };
      };
      groups = {
        helix-ci-broker = { };
        helix-ci-poll = { };
        helix-ci-github = { };
        helix-ci-peers = { };
      };
    };

    systemd = {
      # The broker is named outside `helix-ci-*` on purpose (review S7): the
      # platform's drop-ins (gaming condition, sleep conflict, the CI slice)
      # are for CI workloads, and a socket-activated service whose start is
      # skipped while a connection waits would trip the socket's trigger
      # limit and leave it failed. It holds no workload and stays idle.
      sockets.helix-token-broker = {
        description = "Helix CI token broker socket (peers by uid)";
        wantedBy = [ "sockets.target" ];
        socketConfig = {
          ListenStream = brokerSocket;
          SocketUser = "root";
          SocketGroup = "helix-ci-peers";
          SocketMode = "0660";
          Accept = false;
        };
      };

      services = {
        helix-token-broker = {
          description = "Helix CI token broker (the only App key holder; read-only tokens)";
          requires = [ "helix-token-broker.socket" ];
          serviceConfig = networked // {
            Type = "simple";
            User = "helix-ci-broker";
            Group = "helix-ci-broker";
            LoadCredential = [ "app-key:${cfg.keyFile}" ];
            MemoryMax = "128M";
            RuntimeMaxSec = "1d";
            LimitFSIZE = "1M";
            ExecStart = "${python}/bin/python3 -I -B ${scripts}/helix-ci-broker.py --config ${brokerConfig} --openssl ${pkgs.openssl}/bin/openssl";
          };
        };

        # Root makes github/ (root 0755) and the poller's two directories in
        # it; nothing of the poller's is ever followed (review B1).
        helix-ci-github-dirs = {
          description = "Helix CI shadow: the poller's queue and state directories";
          serviceConfig = sandbox // {
            Type = "oneshot";
            RemainAfterExit = true;
            User = "root";
            CapabilityBoundingSet = [
              "CAP_CHOWN"
              "CAP_FOWNER"
            ];
            PrivateNetwork = true;
            RestrictAddressFamilies = [ "AF_UNIX" ];
            IPAddressDeny = "any";
            MemoryMax = "32M";
            TimeoutStartSec = 30;
            LimitFSIZE = "1M";
            ReadWritePaths = [ stateRoot ];
            ExecStart = "${python}/bin/python3 -I -B ${scripts}/helix-ci-shadow.py --config ${shadowConfig} --make-dirs";
          };
        };

        helix-ci-poll = {
          description = "Helix CI: poll enrolled repositories for eligible heads (shadow)";
          requires = [ "helix-ci-github-dirs.service" ];
          after = [ "helix-ci-github-dirs.service" ];
          serviceConfig = networked // {
            Type = "oneshot";
            User = "helix-ci-poll";
            Group = "helix-ci-poll";
            MemoryMax = "256M";
            TimeoutStartSec = 120;
            LimitFSIZE = "1M";
            ReadWritePaths = [
              queueDir
              pollStateDir
            ];
            ExecStart = "${python}/bin/python3 -I -B ${scripts}/helix-ci-github.py --config ${githubConfig} poll";
          };
        };

        "helix-ci-github-fetch@" = {
          description = "Helix CI: download %i from GitHub (bounded; GitHub and DNS only)";
          path = [
            pkgs.gitMinimal
            pkgs.coreutils
          ];
          serviceConfig = networked // {
            Type = "oneshot";
            User = "helix-ci-github";
            Group = "helix-ci-github";
            MemoryMax = "1G";
            TimeoutStartSec = 300;
            LimitFSIZE = "1G";
            # Only this job's request and download directory are visible.
            TemporaryFileSystem = [ "${stateRoot}:ro" ];
            BindReadOnlyPaths = [ "${stateRoot}/scratch/%i/spool/request.json" ];
            BindPaths = [ "${stateRoot}/scratch/%i/spool/download" ];
            ExecStart = "${python}/bin/python3 -I -B ${scripts}/helix-ci-github.py --config ${githubConfig} download --spool ${stateRoot}/scratch/%i/spool";
          };
        };

        helix-ci-shadow = {
          description = "Helix CI: run the oldest queued GitHub head (shadow; root, no network)";
          serviceConfig = sandbox // {
            Type = "oneshot";
            User = "root";
            # helix-ci-submit makes the job's directories and hands them to the
            # CI users; nothing else.
            # CAP_FSETID keeps the spool's setgid bit when root, outside group
            # helix-ci, sets it (review B2).
            CapabilityBoundingSet = [
              "CAP_CHOWN"
              "CAP_FOWNER"
              "CAP_FSETID"
              "CAP_DAC_OVERRIDE"
            ];
            PrivateNetwork = true;
            RestrictAddressFamilies = [ "AF_UNIX" ];
            IPAddressDeny = "any";
            MemoryMax = "256M";
            TimeoutStartSec = submitTimeoutSec + 120;
            LimitFSIZE = "1G";
            ReadWritePaths = [ stateRoot ];
            ExecStart = "${python}/bin/python3 -I -B ${scripts}/helix-ci-shadow.py --config ${shadowConfig}";
          };
        };
      };

      timers = {
        helix-ci-poll = {
          description = "Helix CI shadow: poll GitHub every minute";
          wantedBy = [ "timers.target" ];
          # OnCalendar=, not OnUnitInactiveSec=: a start skipped by a platform
          # condition (gaming) must not re-fire at once (review S7).
          timerConfig = {
            OnCalendar = "minutely";
            AccuracySec = "10s";
            WakeSystem = false;
          };
        };
        helix-ci-shadow = {
          description = "Helix CI shadow: run queued heads one at a time";
          wantedBy = [ "timers.target" ];
          timerConfig = {
            OnCalendar = "*:*:30";
            AccuracySec = "10s";
            WakeSystem = false;
          };
        };
      };
    };
  };
}
