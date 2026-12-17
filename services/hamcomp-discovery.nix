# hamComp's first persistent worker: a bounded public-GitHub discovery tick.
#
# Disabled by default. Enabling only declares the identity, mount, egress
# containment and units; the worker still runs nothing until the host
# authority has run `hamcomp-discovery-accept` (which installs the
# qualification marker for exactly this closure) and the timer is enabled.
# hamComp owns the application; nothing here grants it policy authority.
{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.helix.hamcomp.discovery;
  hc = import ../config/hamcomp.nix;
  infernalnexus = import ../config/infernalnexus.nix;
  helix = import ../config/helix.nix;

  inference = if cfg.inference.enable then "yes" else "no";
  python = pkgs.python3;
  hamllm = pkgs.callPackage ../packages/hamllm.nix { };
  nvidiaSmiPath = config.hardware.nvidia.package.bin;

  # Immutable reviewed source: a byte copy of vendor/hamcomp (vendor/sources.json
  # records the upstream commit). Never a mutable user checkout.
  workerSource = lib.fileset.toSource {
    root = ../vendor/hamcomp;
    # Only the modules the discovery worker imports. The vendored snapshot also
    # carries hamComp's build, verifier and launch code; selecting at the source
    # means game-side changes cannot alter this closure, its qualified identity
    # or force re-commissioning of an unrelated service.
    fileset = lib.fileset.unions (
      map (name: ../vendor/hamcomp/hamcomp/${name}) [
        "__init__.py"
        "bloodborne.py"
        "discovery_worker.py"
        "local_advice.py"
        "research.py"
        "research_agent.py"
        "reviews.py"
        "paths.py"
        "provenance.py"
        "storage.py"
        "sources/__init__.py"
        "sources/github.py"
      ]
    );
  };

  profileStage = "/run/hamcomp-discovery/hamllm";
  hamllmProfiles = "${helix.home}/.local/state/hamllm/profiles.json";

  # The service identity may use loopback only for Ollama, and only when the
  # inference tier is enabled. The same rules are asserted by the probe.
  nftRules = pkgs.writeText "hamcomp-discovery.nft" ''
    add table inet hamcomp_discovery
    flush table inet hamcomp_discovery
    table inet hamcomp_discovery {
      # Filled by hamcomp-discovery-egress-refresh from DNS; entries expire.
      set egress4 {
        type ipv4_addr
        flags timeout
        timeout 30m
      }
      set egress6 {
        type ipv6_addr
        flags timeout
        timeout 30m
      }
      chain output {
        type filter hook output priority filter; policy accept;
        meta skuid ${toString hc.uid} jump discovery
      }
      chain discovery {
        ct state established,related accept
        ${lib.optionalString cfg.inference.enable ''oifname "lo" ip daddr 127.0.0.1 tcp dport ${toString hc.ollamaPort} accept''}
        ip daddr ${hc.resolver} udp dport 53 accept
        ip daddr ${hc.resolver} tcp dport 53 accept
        ip daddr @egress4 tcp dport 443 accept
        ip6 daddr @egress6 tcp dport 443 accept
        counter drop
      }
    }
  '';

  refresh = pkgs.writeShellApplication {
    name = "hamcomp-discovery-egress-refresh";
    runtimeInputs = with pkgs; [
      coreutils
      gawk
      getent
      nftables
    ];
    text = ''
      hosts=(${lib.escapeShellArgs hc.egressHosts})
    ''
    + builtins.readFile ../scripts/hamcomp-discovery-egress-refresh.sh;
  };

  # One sandbox for the worker and the containment probe, so the probe proves
  # the properties the worker actually runs with.
  sandbox = {
    User = hc.user;
    Group = hc.group;
    WorkingDirectory = "/var/empty";
    UMask = "0077";
    Environment = [
      "PYTHONPATH=${workerSource}"
      "PYTHONNOUSERSITE=1"
      "PYTHONDONTWRITEBYTECODE=1"
      "HOME=/run/hamcomp-discovery"
      "HAMLLM_STATE_DIR=${profileStage}"
    ];
    RuntimeDirectory = "hamcomp-discovery";
    RuntimeDirectoryMode = "0700";
    NoNewPrivileges = true;
    PrivateTmp = true;
    PrivateDevices = true;
    ProtectSystem = "strict";
    ProtectHome = true;
    ProtectProc = "invisible";
    ProcSubset = "pid";
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectKernelLogs = true;
    ProtectControlGroups = true;
    ProtectClock = true;
    ProtectHostname = true;
    RestrictSUIDSGID = true;
    RestrictNamespaces = true;
    RestrictRealtime = true;
    LockPersonality = true;
    MemoryDenyWriteExecute = true;
    CapabilityBoundingSet = "";
    AmbientCapabilities = "";
    SystemCallArchitectures = "native";
    SystemCallFilter = [
      "@system-service"
      "~@privileged"
      "~@resources"
    ];
    RestrictAddressFamilies = [
      "AF_UNIX"
      "AF_INET"
      "AF_INET6"
    ];
    ReadWritePaths = [ hc.mountPoint ];
    # The owner's NAS mount maps every file to tristan and is world-readable;
    # the worker must never see it, the ROM archive, NVMe, or any secret.
    InaccessiblePaths = [
      "-/mnt/infernalnexus"
      "-/mnt/games_nvme"
      "-/mnt/helix_ssd_a"
      "-/mnt/helix_ssd_b"
      "-/mnt/helix_ssd_c"
      "-/mnt/hamcomp-workspace"
      "-/etc/nixos/secrets"
      "-/run/user"
      "-/run/docker.sock"
      "-/var/run/docker.sock"
    ];
    CPUQuota = "25%";
    MemoryMax = "512M";
    TasksMax = 32;
    Nice = 15;
    IOSchedulingClass = "idle";
  };

  gate = pkgs.writeShellApplication {
    name = "hamcomp-discovery-gate";
    runtimeInputs = with pkgs; [
      coreutils
      gawk
      gnugrep
      iproute2
      nftables
      procps
      systemd
      nvidiaSmiPath
    ];
    text = ''
      marker=${lib.escapeShellArg hc.qualificationMarker}
      freeze=${lib.escapeShellArg hc.changeFreeze}
      worker=${lib.escapeShellArg "${identity}"}
      uid=${toString hc.uid}
      resolver=${lib.escapeShellArg hc.resolver}
      gateway_prefix=${lib.escapeShellArg hc.lanGatewayPrefix}
      max_load=${toString hc.maxLoad1}
      min_memory_mib=${toString hc.minAvailableMemoryMiB}
      max_gpu_util=${toString hc.maxGpuUtilisationPercent}
      max_gpu_mem=${toString hc.maxGpuMemoryMiB}
      busy_processes=(${lib.escapeShellArgs hc.busyProcesses})
    ''
    + lib.optionalString config.helix.resources.enable ''
      if ! ${config.helix.resources.command} admit; then
        printf "hamcomp gate: skipped: Helix resource policy\n" >&2
        exit 1
      fi
    ''
    + lib.optionalString (config.helix.resources.enable && cfg.inference.enable) ''
      # One local-inference client at a time: a second model evicts the first and both thrash (audit 2026-12-17).
      if ! ${pkgs.util-linux}/bin/flock --nonblock ${inferenceLease} true; then
        printf "hamcomp gate: skipped: inference lease held by another client\n" >&2
        exit 1
      fi
    ''
    + builtins.readFile ../scripts/hamcomp-discovery-gate.sh;
  };

  probe = pkgs.writeShellApplication {
    name = "hamcomp-discovery-probe";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.gawk
      python
    ];
    text = ''
      uid=${toString hc.uid}
      gid=${toString hc.gid}
      mountpoint=${lib.escapeShellArg hc.mountPoint}
      resolver=${lib.escapeShellArg hc.resolver}
      egress_hosts=(${lib.escapeShellArgs hc.egressHosts})
      inference=${inference}
      ollama_port=${toString hc.ollamaPort}
    ''
    + builtins.readFile ../scripts/hamcomp-discovery-probe.sh;
  };

  gateMode = if cfg.inference.enable then "discovery-inference" else "discovery";
  # Take the shared inference lease around every hamComp command that calls Ollama; busy means the tick quietly does nothing.
  inferenceLease = "/run/helix-resources/inference";
  leased = lib.optionals (config.helix.resources.enable && cfg.inference.enable) [
    "${pkgs.util-linux}/bin/flock"
    "--nonblock"
    "--conflict-exit-code"
    "0"
    inferenceLease
  ];

  stageProfiles = pkgs.writeShellApplication {
    name = "hamcomp-discovery-stage-profiles";
    runtimeInputs = [
      pkgs.coreutils
      python
    ];
    text = ''
      # Root copies the owner's evaluated hamLLM profiles into the worker's
      # private runtime directory. The worker never reads the owner's home.
      python3 -I - ${lib.escapeShellArg hamllmProfiles} <<'PY'
      import json, sys
      with open(sys.argv[1], encoding="utf-8") as handle:
          assert isinstance(json.load(handle), dict)
      PY
      install -D -m 0400 -o ${toString hc.uid} -g ${toString hc.gid} \
        ${lib.escapeShellArg hamllmProfiles} ${lib.escapeShellArg "${profileStage}/profiles.json"}
    '';
  };

  # Everything the marker binds to. Any change to code, configuration,
  # sandbox, rules or gate changes this path and so voids qualification.
  # The gate and acceptance script are host-authority code and are excluded:
  # they embed this path, so including them would be circular; the unit that
  # names them is itself part of the reviewed system closure.
  identity = pkgs.writeText "hamcomp-discovery-identity" (
    builtins.toJSON {
      inherit (hc) uid mountPoint;
      inherit (hc) source;
      worker = "${workerSource}";
      python = "${python}";
      probe = "${probe}";
      stage = "${stageProfiles}";
      rules = "${nftRules}";
      refresh = "${refresh}";
      inference = cfg.inference.enable;
      hamllm = if cfg.inference.enable then "${hamllm}" else null;
      campaign = cfg.bloodborne.enable;
      inherit sandbox;
    }
  );

  accept = pkgs.writeShellApplication {
    name = "hamcomp-discovery-accept";
    runtimeInputs = with pkgs; [
      coreutils
      cifs-utils
      gnugrep
      nftables
      python
      systemd
      util-linux
    ];
    text = ''
      freeze=${lib.escapeShellArg hc.changeFreeze}
      credentials=${lib.escapeShellArg hc.credentialsFile}
      marker=${lib.escapeShellArg hc.qualificationMarker}
      mountpoint=${lib.escapeShellArg hc.mountPoint}
      worker=${lib.escapeShellArg "${identity}"}
      nas_host=${lib.escapeShellArg infernalnexus.host}
      own_subtree=${lib.escapeShellArg "nas1/data/hamcomp/autonomy/discovery"}
      gate=${gate}/bin/hamcomp-discovery-gate
      inference=${inference}
      siblings=(
        nas1
        nas1/data
        nas1/data/hamcomp
        nas1/data/hamcomp/autonomy
        nas1/data/media
        nas1/data/backups
        roms
      )
    ''
    + builtins.readFile ../scripts/hamcomp-discovery-accept.sh;
  };
in
{
  options.helix.hamcomp.discovery = {
    enable = lib.mkEnableOption "the declarations for hamComp's bounded discovery worker (runs nothing until accepted)";
    timer.enable = lib.mkEnableOption "the idle-gated catalogue research timer (only after hamcomp-discovery-accept has passed)";
    bloodborne.enable = lib.mkEnableOption "the serial, local-only Bloodborne research assignment";
    inference.enable = lib.mkEnableOption "advisory classification through local hamLLM (second gate: loopback, cloud-disabled Ollama and an idle GPU)";
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = !cfg.bloodborne.enable || cfg.inference.enable;
        message = "Bloodborne campaign requires the qualified local inference tier.";
      }
      {
        assertion = !cfg.timer.enable || cfg.enable;
        message = "helix.hamcomp.discovery.timer requires the discovery declarations.";
      }
      {
        assertion = !cfg.inference.enable || config.services.ollama.host == "127.0.0.1";
        message = "hamComp inference requires loopback-only Ollama.";
      }
      {
        assertion =
          !cfg.inference.enable || config.services.ollama.environmentVariables.OLLAMA_NO_CLOUD or "" == "1";
        message = "hamComp inference requires Ollama cloud features to be disabled (OLLAMA_NO_CLOUD=1).";
      }
    ];

    users.groups.${hc.group}.gid = hc.gid;
    users.users.${hc.user} = {
      isSystemUser = true;
      inherit (hc) uid;
      inherit (hc) group;
      home = "/var/empty";
      shell = "${pkgs.shadow}/bin/nologin";
      description = "hamComp discovery worker";
    };

    environment.systemPackages = [ accept ];
    systemd = {
      tmpfiles.rules = [ "d ${hc.stateDirectory} 0755 root root -" ];

      # Dedicated SMB account, mounted only for this subtree. Not the owner's
      # nas1 mount; the credentials file stays outside Git and the Nix store.
      mounts = [
        {
          description = "hamComp discovery state (dedicated SMB identity)";
          what = hc.source;
          where = hc.mountPoint;
          type = "cifs";
          wants = [ "network-online.target" ];
          after = [ "network-online.target" ];
          options = lib.concatStringsSep "," [
            "credentials=${hc.credentialsFile}"
            "uid=${toString hc.uid}"
            "gid=${toString hc.gid}"
            "forceuid"
            "forcegid"
            "file_mode=0600"
            "dir_mode=0700"
            "vers=${infernalnexus.smbVersion}"
            "sec=${infernalnexus.security}"
            "nosuid"
            "nodev"
            "noexec"
            "soft"
          ];
          mountConfig.TimeoutSec = infernalnexus.mountTimeout;
          unitConfig.StartLimitIntervalSec = 0;
        }
      ];
      automounts = [
        {
          description = "Automount hamComp discovery state";
          where = hc.mountPoint;
          wantedBy = [ "multi-user.target" ];
          automountConfig = {
            TimeoutIdleSec = infernalnexus.idleTimeout;
            DirectoryMode = "0755";
          };
        }
      ];

      services = {
        hamcomp-discovery-egress = {
          description = "hamComp discovery egress containment";
          serviceConfig = {
            Type = "oneshot";
            RemainAfterExit = true;
            ExecStart = "${pkgs.nftables}/bin/nft -f ${nftRules}";
            ExecStop = "-${pkgs.nftables}/bin/nft delete table inet hamcomp_discovery";
          };
        };

        hamcomp-discovery = {
          description = "hamComp bounded public discovery tick";
          requires = [ "hamcomp-discovery-egress.service" ];
          after = [
            "hamcomp-discovery-egress.service"
            "network-online.target"
          ];
          wants = [ "network-online.target" ];
          unitConfig = {
            RequiresMountsFor = hc.mountPoint;
          }
          // lib.optionalAttrs config.helix.resources.enable {
            ConditionPathExists = "!/run/helix-resources/gaming";
          };
          serviceConfig =
            sandbox
            // {
              Type = "oneshot";
              # Independent gate: root, from the store, evaluated before anything
              # else. Non-zero skips the tick; the worker cannot influence it.
              ExecCondition = "+${gate}/bin/hamcomp-discovery-gate ${gateMode}";
              ExecStartPre = [
                "+${refresh}/bin/hamcomp-discovery-egress-refresh"
              ]
              ++ lib.optional cfg.inference.enable "+${stageProfiles}/bin/hamcomp-discovery-stage-profiles";
              ExecStart = lib.concatStringsSep " " (
                leased
                ++ lib.optionals cfg.bloodborne.enable [
                  "${pkgs.coreutils}/bin/timeout"
                  "--kill-after=5s"
                  "600s"
                ]
                ++ [
                  "${python}/bin/python3"
                  "-m"
                  "hamcomp.discovery_worker"
                  "--once"
                ]
                ++ lib.optionals cfg.inference.enable [
                  "--hamllm"
                  "${hamllm}/bin/hamllm"
                ]
              );
              # General catalogue discovery always runs first. A campaign step
              # is serialized in the same sandbox and cannot make discovery fail.
              ExecStartPost = lib.optional cfg.bloodborne.enable "-${
                lib.concatStringsSep " " (
                  leased
                  ++ [
                    "${pkgs.coreutils}/bin/timeout --kill-after=5s 105s ${python}/bin/python3 -m hamcomp.bloodborne --hamllm ${hamllm}/bin/hamllm"
                  ]
                )
              }";
              TimeoutStartSec =
                if cfg.bloodborne.enable then
                  720
                else if cfg.inference.enable then
                  600
                else
                  150;
              # Exit 2 is a recorded deferral (NAS down, fetch failed, model
              # declined): silent by contract, inspectable in the journal.
              SuccessExitStatus = 2;
              StandardOutput = "journal";
              StandardError = "journal";
            }
            // lib.optionalAttrs config.helix.resources.enable {
              TimeoutStopSec = "15s";
            };
        };

        hamcomp-discovery-probe = {
          description = "hamComp discovery containment probe (attended acceptance only)";
          requires = [ "hamcomp-discovery-egress.service" ];
          after = [ "hamcomp-discovery-egress.service" ];
          unitConfig.RequiresMountsFor = hc.mountPoint;
          serviceConfig = sandbox // {
            Type = "oneshot";
            ExecStartPre = "+${refresh}/bin/hamcomp-discovery-egress-refresh";
            ExecStart = "${probe}/bin/hamcomp-discovery-probe";
            TimeoutStartSec = 120;
          };
        };
      };

      timers.hamcomp-discovery = lib.mkIf cfg.timer.enable {
        description = "Schedule hamComp discovery ticks";
        wantedBy = [ "timers.target" ];
        timerConfig = {
          OnBootSec = "20min";
          OnUnitActiveSec = "20min";
          RandomizedDelaySec = "2min";
          Unit = "hamcomp-discovery.service";
        };
      };
    };
  };
}
