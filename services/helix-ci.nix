{
  config,
  lib,
  pkgs,
  ...
}:

# Helix CI, increment 2 (Operation Captive Power): the jailed one-shot
# launcher, the local input path and the strict host verdict. docs/helix-ci.md
# describes the design; this module only declares it.
#
# `helix.ci.enable` defaults to false. Enabling it installs units and
# commands but starts nothing: every run is an explicit owner command
# (helix-ci-run, helix-ci-activation-check). The owner activates only after
# the increment 2 activation checklist passes (docs/helix-ci.md).
#
# Units, all in helix-ci.slice and all with ceilings outside the guest:
#   helix-ci-job-<recipe>@<id>       Cloud Hypervisor for one job (one template
#                                    per recipe, so RuntimeMaxSec is a real unit
#                                    property; review M5)
#   helix-ci-probe-<recipe>@<id>     the same unit with HELIX_CI_PROBE=1: the
#                                    posture probe instead of the VMM (M13)
#   helix-ci-guestprobe-svm-probe@<id>  the same sandbox, booting the
#                                    guest-root probe image (B1, H7)
#   helix-ci-fetch@<id>              verifies a submitted input (B2, H1, H2)
#   helix-ci-dispatch@<id>           launches, watches, decides (H6, M4, M5, M8)
let
  cfg = config.helix.ci;
  helix = import ../config/helix.nix;
  infernalnexus = import ../config/infernalnexus.nix;
  python = pkgs.python312;
  stateRoot = "/var/lib/helix-ci";
  images = {
    job = import ../ci/image.nix { };
    probe = import ../ci/image.nix { variant = "probe"; };
  };
  recipes = images.job.config.helix.ciGuest.recipes;
  recipesJson = "${images.job}/recipes.json";

  # The job ceilings (owner decision D3: one worker, 4 cores, 4 GiB, idle
  # priority, external enforcement). CPUs 4-7 and their SMT siblings 12-15.
  vcpus = 4;
  guestMemoryMiB = 4096;
  memoryMax = 4608 * 1024 * 1024;
  allowedCPUs = "4-7,12-15";
  # The host ceiling sits above the guest's own deadlines (boot, input
  # clone and the recipe timeout), so a guest-side timeout is still recorded
  # by the guest; the host ceiling catches a guest that stops cooperating.
  bootMarginSec = 300;
  runtimeFor = recipe: recipe.timeoutSec + bootMarginSec;
  probeRuntimeSec = 120;

  # What the posture probe must find denied, from Helix's own configuration.
  mountPoints = lib.filter (path: lib.hasPrefix "/mnt" path || lib.hasPrefix "/media" path) (
    builtins.attrNames config.fileSystems ++ map (mount: mount.where) config.systemd.mounts
  );
  posture = {
    denied_paths = [
      "/home"
      "/home/${helix.user}"
      "/root"
      "/mnt"
      "/media"
      "/srv"
      "/run/user"
      "/etc/helix-ci"
      "/etc/nixos"
      "/etc/nixos/secrets"
      "/etc/shadow"
      "/etc/ssh"
      "/var/lib"
      stateRoot
      "${stateRoot}/spool"
      "${stateRoot}/jobs"
      "${stateRoot}/results"
      "/boot"
      "/nix/var"
      "/run/current-system"
      "/run/helix-resources"
      "/run/helix-resources/lease"
      "/run/dbus"
      "/run/systemd"
      "/dev/dri"
      "/dev/nvidia0"
      "/dev/nvidiactl"
      "/dev/vhost-net"
      "/dev/vhost-vsock"
      "/dev/vsock"
      "/dev/mem"
      "/dev/nvme0n1"
    ]
    ++ mountPoints;
    denied_sockets = [
      "/run/dbus/system_bus_socket"
      "/run/systemd/journal/socket"
      "/run/systemd/journal/stdout"
      "/run/systemd/private"
      "/run/systemd/userdb/io.systemd.DynamicUser"
      "/run/systemd/userdb/io.systemd.Multiplexer"
      "/run/nscd/socket"
      "/home/${helix.user}/.1password/agent.sock"
    ];
    denied_tcp = [
      [
        infernalnexus.host
        53
      ]
      [
        infernalnexus.host
        445
      ]
      [
        "127.0.0.1"
        11434
      ]
      [
        "1.1.1.1"
        443
      ]
    ];
    rw_paths = [
      "/dev/kvm"
      "/job/result.raw"
      "/job/serial.log"
      "/job/console.log"
    ];
    ro_paths = [
      "/job/input.raw"
      "/job/args"
    ];
    group = config.users.groups.kvm.gid;
    # systemd's DynamicUser= range.
    dynamic_uid_range = [
      61184
      65519
    ];
  };
  postureSpec = pkgs.writeText "helix-ci-posture.json" (builtins.toJSON posture);
  expected = lib.mapAttrs (_: expectedFor) runtimeSeconds;

  hostScripts = pkgs.runCommand "helix-ci-host-scripts" { } ''
    mkdir -p "$out"
    for name in helix-ci-dispatch helix-ci-verdict helix-ci-fetch helix-ci-pack helix-ci-posture-probe; do
      cp ${../scripts}/"$name".py "$out/$name.py"
    done
  '';

  launcher =
    name: image:
    pkgs.writeShellScript "helix-ci-vmm-${name}" (
      builtins.replaceStrings
        [
          "@recipe@"
          "@image@"
          "@python@"
          "@postureProbe@"
          "@postureSpec@"
          "@cloudHypervisor@"
          "@vcpus@"
          "@memoryMiB@"
        ]
        [
          (lib.escapeShellArg name)
          (lib.escapeShellArg "${image}")
          "${python}/bin/python3"
          "${hostScripts}/helix-ci-posture-probe.py"
          "${postureSpec}"
          "${pkgs.cloud-hypervisor}/bin/cloud-hypervisor"
          (toString vcpus)
          (toString guestMemoryMiB)
        ]
        (builtins.readFile ../scripts/helix-ci-vmm.sh)
    );

  # The single source of truth for the job sandbox (review M1, L3): every
  # job, probe and guest-probe template is built from it, and the dispatcher
  # checks the effective values before each launch (M5).
  ciSandbox = runtimeSec: {
    Type = "simple";
    Slice = "helix-ci.slice";
    DynamicUser = true;
    SupplementaryGroups = [ "kvm" ];
    # Devices: only /dev/kvm, bound into a private /dev.
    PrivateDevices = true;
    DevicePolicy = "closed";
    DeviceAllow = [ "/dev/kvm rw" ];
    BindPaths = [
      "/dev/kvm"
      "${stateRoot}/jobs/%i/result.raw:/job/result.raw"
      "${stateRoot}/jobs/%i/serial.log:/job/serial.log"
      "${stateRoot}/jobs/%i/console.log:/job/console.log"
    ];
    BindReadOnlyPaths = [
      "${stateRoot}/jobs/%i/input.raw:/job/input.raw"
      "${stateRoot}/jobs/%i/args:/job/args"
    ];
    # Network: none at all.
    PrivateNetwork = true;
    IPAddressDeny = "any";
    RestrictAddressFamilies = [ "AF_UNIX" ];
    # Filesystem: the confinement chroot holds only the launcher's closure
    # and the five job files; these keep the owner's and the CI state paths
    # out even if a future change widened the root.
    ProtectSystem = "strict";
    ProtectHome = true;
    InaccessiblePaths = [
      "-/mnt"
      "-/media"
      "-/run/user"
      "-/home"
      "-${stateRoot}/spool"
      "-${stateRoot}/results"
    ];
    PrivateTmp = true;
    PrivateIPC = true;
    PrivateUsers = false;
    UMask = "0077";
    KeyringMode = "private";
    RemoveIPC = true;
    # /proc and the kernel.
    ProtectProc = "invisible";
    ProcSubset = "pid";
    ProtectKernelTunables = true;
    ProtectKernelModules = true;
    ProtectKernelLogs = true;
    ProtectControlGroups = true;
    ProtectClock = true;
    ProtectHostname = true;
    # Privilege.
    CapabilityBoundingSet = "";
    AmbientCapabilities = "";
    NoNewPrivileges = true;
    RestrictNamespaces = true;
    RestrictSUIDSGID = true;
    RestrictRealtime = true;
    LockPersonality = true;
    SystemCallArchitectures = "native";
    SystemCallFilter = [ "@system-service" ];
    # Resources, all outside the guest.
    MemoryMax = toString memoryMax;
    MemorySwapMax = "0";
    CPUQuota = "${toString (vcpus * 100)}%";
    AllowedCPUs = allowedCPUs;
    CPUWeight = "idle";
    CPUSchedulingPolicy = "idle";
    Nice = 19;
    IOSchedulingClass = "idle";
    TasksMax = 64;
    RuntimeMaxSec = runtimeSec;
    TimeoutStopSec = 5;
    LimitCORE = 0;
    LimitFSIZE = "64M";
    LimitNOFILE = 1024;
    # Logs (L4, M12).
    StandardOutput = "journal";
    StandardError = "journal";
    LogRateLimitIntervalSec = "30s";
    LogRateLimitBurst = 200;
    LogLevelMax = "notice";
    # Gaming always wins at admission; the dispatcher also stops a running
    # job the moment a game starts.
    ExecCondition = lib.optional config.helix.resources.enable "+${config.helix.resources.command} admit";
  };

  jobTemplate =
    {
      description,
      name,
      image,
      runtimeSec,
      probe ? false,
    }:
    {
      inherit description;
      confinement = {
        enable = true;
        mode = "full-apivfs";
        binSh = null;
      };
      conflicts = [ "sleep.target" ];
      before = [ "sleep.target" ];
      unitConfig = {
        ConditionPathExists = "!/run/helix-resources/gaming";
        CollectMode = "inactive";
      };
      serviceConfig = ciSandbox runtimeSec // {
        ExecStart = "${launcher name image}";
        Environment = lib.optional probe "HELIX_CI_PROBE=1";
      };
    };

  # The values the dispatcher requires `systemctl show` to report (M5).
  expectedFor = runtimeSec: {
    MemoryMax = {
      kind = "eq";
      value = toString memoryMax;
    };
    MemorySwapMax = {
      kind = "eq";
      value = "0";
    };
    TasksMax = {
      kind = "eq";
      value = "64";
    };
    RuntimeMaxUSec = {
      kind = "usec";
      value = runtimeSec * 1000000;
    };
    TimeoutStopUSec = {
      kind = "usec";
      value = 5000000;
    };
    CPUQuotaPerSecUSec = {
      kind = "usec";
      value = vcpus * 1000000;
    };
    AllowedCPUs = {
      kind = "eq";
      value = "4-7 12-15";
    };
    CPUWeight = {
      kind = "eq";
      value = "idle";
    };
    CPUSchedulingPolicy = {
      kind = "eq";
      value = "5";
    };
    Nice = {
      kind = "eq";
      value = "19";
    };
    IOSchedulingClass = {
      kind = "eq";
      value = "3";
    };
    DevicePolicy = {
      kind = "eq";
      value = "closed";
    };
    DeviceAllow = {
      kind = "device-allow";
      value = "/dev/kvm rw";
    };
    PrivateDevices = {
      kind = "eq";
      value = "yes";
    };
    PrivateNetwork = {
      kind = "eq";
      value = "yes";
    };
    IPAddressDeny = {
      kind = "deny-all";
      value = "any";
    };
    RestrictAddressFamilies = {
      kind = "eq";
      value = "AF_UNIX";
    };
    DynamicUser = {
      kind = "eq";
      value = "yes";
    };
    SupplementaryGroups = {
      kind = "eq";
      value = "kvm";
    };
    ProtectProc = {
      kind = "eq";
      value = "invisible";
    };
    ProcSubset = {
      kind = "eq";
      value = "pid";
    };
    ProtectHome = {
      kind = "eq";
      value = "yes";
    };
    ProtectSystem = {
      kind = "eq";
      value = "strict";
    };
    NoNewPrivileges = {
      kind = "eq";
      value = "yes";
    };
    CapabilityBoundingSet = {
      kind = "eq";
      value = "";
    };
    LimitCORE = {
      kind = "eq";
      value = "0";
    };
    LimitFSIZE = {
      kind = "eq";
      value = toString (64 * 1024 * 1024);
    };
    RootDirectory = {
      kind = "nonempty";
      value = "";
    };
    Slice = {
      kind = "eq";
      value = "helix-ci.slice";
    };
  };

  templates =
    lib.concatMapAttrs (name: recipe: {
      "helix-ci-job-${name}@" = jobTemplate {
        description = "Helix CI job ${name} %i (Cloud Hypervisor, no network)";
        inherit name;
        image = images.job;
        runtimeSec = runtimeFor recipe;
      };
      "helix-ci-probe-${name}@" = jobTemplate {
        description = "Helix CI posture probe in the ${name} job template %i";
        inherit name;
        image = images.job;
        runtimeSec = runtimeFor recipe;
        probe = true;
      };
    }) recipes
    // {
      "helix-ci-guestprobe-svm-probe@" = jobTemplate {
        description = "Helix CI guest-root probe %i (SVM hidden, reset ends the VMM)";
        name = "svm-probe";
        image = images.probe;
        runtimeSec = probeRuntimeSec;
      };
    };

  runtimeSeconds = lib.mapAttrs (_: runtimeFor) recipes // {
    svm-probe = probeRuntimeSec;
  };

  ciConfig = pkgs.writeText "helix-ci-config.json" (
    builtins.toJSON {
      spool = "${stateRoot}/spool";
      jobs = "${stateRoot}/jobs";
      results = "${stateRoot}/results";
      recipes = recipesJson;
      systemctl = "${config.systemd.package}/bin/systemctl";
      gamingPath = "/run/helix-resources/gaming";
      inherit bootMarginSec;
      images = {
        job = "${images.job}";
        probe = "${images.probe}";
      };
      inherit expected;
    }
  );

  # Trusted host units: bounded, no network, no owner paths (review H2).
  hostUnit = {
    Type = "oneshot";
    Slice = "helix-ci.slice";
    MemorySwapMax = "0";
    TasksMax = 64;
    CPUWeight = "idle";
    Nice = 19;
    LimitCORE = 0;
    PrivateNetwork = true;
    RestrictAddressFamilies = [ "AF_UNIX" ];
    IPAddressDeny = "any";
    ProtectSystem = "strict";
    ProtectHome = true;
    InaccessiblePaths = [
      "-/mnt"
      "-/media"
      "-/run/user"
    ];
    PrivateTmp = true;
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
    SystemCallArchitectures = "native";
    SystemCallFilter = [ "@system-service" ];
    UMask = "0027";
    LogRateLimitIntervalSec = "30s";
    LogRateLimitBurst = 200;
  };

  helixCiSubmit = pkgs.writeScriptBin "helix-ci-submit" (
    builtins.replaceStrings
      [ "#!/usr/bin/env python3" "@config@" ]
      [ "#!${python}/bin/python3 -I" "${ciConfig}" ]
      (builtins.readFile ../scripts/helix-ci-submit.py)
  );
  helixCiRun = pkgs.writeShellScriptBin "helix-ci-run" (
    builtins.replaceStrings
      [ "@python@" "@pack@" ]
      [ "${python}/bin/python3" "${hostScripts}/helix-ci-pack.py" ]
      (builtins.readFile ../scripts/helix-ci-run.sh)
  );
  helixCiActivationCheck = pkgs.writeShellScriptBin "helix-ci-activation-check" (
    builtins.replaceStrings
      [ "@cloudHypervisor@" "@recipes@" ]
      [
        "${pkgs.cloud-hypervisor}/bin/cloud-hypervisor"
        (lib.concatStringsSep " " (builtins.attrNames recipes))
      ]
      (builtins.readFile ../scripts/helix-ci-activation-check.sh)
  );
in
{
  options.helix.ci = {
    enable = lib.mkEnableOption "Helix CI's jailed one-shot launcher (Operation Captive Power, increment 2; owner commands only)";
    package = lib.mkOption {
      type = lib.types.attrs;
      internal = true;
      readOnly = true;
      default = {
        inherit
          ciConfig
          ciSandbox
          expected
          hostScripts
          images
          launcher
          posture
          postureSpec
          recipes
          runtimeSeconds
          templates
          ;
        commands = [
          helixCiSubmit
          helixCiRun
          helixCiActivationCheck
        ];
      };
      description = "Derived Helix CI values, exposed for the invariants.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = config.helix.resources.enable;
        message = "helix.ci runs only under the Helix gaming arbiter (helix.resources.enable).";
      }
      {
        assertion = config.security.polkit.enable;
        message = "helix.ci's dispatcher starts job units through a polkit rule (security.polkit.enable).";
      }
    ];

    users = {
      users = {
        helix-ci = {
          isSystemUser = true;
          group = "helix-ci";
          description = "Helix CI dispatcher";
        };
        helix-ci-fetch = {
          isSystemUser = true;
          group = "helix-ci-fetch";
          description = "Helix CI input verification";
        };
      };
      groups = {
        helix-ci = { };
        helix-ci-fetch = { };
      };
    };

    systemd = {
      slices.helix-ci = {
        description = "Helix CI (preemptible; every unit has its own ceilings)";
        sliceConfig = {
          ManagedOOMMemoryPressure = "kill";
          MemoryMax = "6G";
          MemorySwapMax = "0";
          CPUWeight = "idle";
        };
      };

      tmpfiles.rules = [
        "d ${stateRoot} 0755 root root -"
        "d ${stateRoot}/spool 0711 root root -"
        "d ${stateRoot}/jobs 0700 helix-ci helix-ci -"
        "d ${stateRoot}/results 0750 helix-ci helix-ci 30d"
      ];

      services = templates // {
        "helix-ci-fetch@" = {
          description = "Helix CI: verify submitted input %i (bounded, no network)";
          path = [ pkgs.gitMinimal ];
          unitConfig.ConditionPathExists = "!/run/helix-resources/gaming";
          serviceConfig = hostUnit // {
            User = "helix-ci-fetch";
            Group = "helix-ci-fetch";
            SupplementaryGroups = [ "helix-ci" ];
            MemoryMax = "1G";
            # RuntimeMaxSec= is ignored for oneshot units (systemd-analyze
            # verify says so); a oneshot's run is bounded by TimeoutStartSec=.
            TimeoutStartSec = 300;
            LimitFSIZE = "1G";
            ReadWritePaths = [ "${stateRoot}/spool/%i" ];
            InaccessiblePaths = hostUnit.InaccessiblePaths ++ [
              "-${stateRoot}/jobs"
              "-${stateRoot}/results"
            ];
            ExecStart = "${python}/bin/python3 -I -B ${hostScripts}/helix-ci-fetch.py --recipes ${recipesJson} --spool ${stateRoot}/spool/%i";
          };
        };
        "helix-ci-dispatch@" = {
          description = "Helix CI: dispatch %i (launch, watch, decide)";
          serviceConfig = hostUnit // {
            User = "helix-ci";
            Group = "helix-ci";
            MemoryMax = "512M";
            TimeoutStartSec = lib.foldl' lib.max 0 (builtins.attrValues runtimeSeconds) + 600;
            LimitFSIZE = "128M";
            ReadWritePaths = [
              "${stateRoot}/jobs"
              "${stateRoot}/results"
            ];
            ExecStart = "${python}/bin/python3 -I -B ${hostScripts}/helix-ci-dispatch.py --config ${ciConfig} %i";
          };
        };
      };
    };

    # The dispatcher (and nothing else) may start and stop job, probe and
    # guest-probe instances whose names it generated; it cannot touch any
    # other unit.
    security.polkit.extraConfig = ''
      polkit.addRule(function(action, subject) {
        if (action.id == "org.freedesktop.systemd1.manage-units" && subject.user == "helix-ci") {
          var unit = action.lookup("unit");
          var verb = action.lookup("verb");
          if (unit && /^helix-ci-(job|probe|guestprobe)-[a-z0-9-]+@[0-9a-f]{32}\.service$/.test(unit)
              && (verb == "start" || verb == "stop")) {
            return polkit.Result.YES;
          }
        }
      });
    '';

    environment.systemPackages = [
      helixCiSubmit
      helixCiRun
      helixCiActivationCheck
    ];
  };
}
