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
# It runs on the increment 3 host platform (services/helix-ci-platform.nix),
# which it requires. The platform owns, through drop-ins on every
# `helix-ci-*` unit: the slices (helix-ci.slice; jobs in helix-ci-job.slice),
# root admission, gaming and sleep conflicts, the 5 s stop, and the
# loop-mounted /var/lib/helix-ci with its scratch/ and results/ directories,
# recovery and rotation. This module declares only what a unit does and its
# own sandbox and ceilings.
#
# Units:
#   helix-ci-job-<recipe>@<id>        Cloud Hypervisor for one job (one template
#                                     per recipe, so RuntimeMaxSec is a real unit
#                                     property; review M5)
#   helix-ci-job-probe-<recipe>@<id>  the same unit with HELIX_CI_PROBE=1: the
#                                     posture probe instead of the VMM (M13)
#   helix-ci-job-guestprobe@<id>      the same sandbox, booting the guest-root
#                                     probe image (B1, H7)
#   helix-ci-fetch@<id>               verifies a submitted input (B2, H1, H2)
#   helix-ci-dispatch@<id>            launches, watches, decides (H6, M4, M5, M8)
# Every VMM template is named helix-ci-job-*, so the platform's job drop-in
# (helix-ci-job-.service.d) applies to all of them alike: the same slice,
# admission and limits for a probe as for the job it stands in for.
#
# Per-job state lives in /var/lib/helix-ci/scratch/<id> on the platform's
# image, which recovery clears after a reboot or resume:
#   scratch/<id>/            helix-ci:helix-ci 0750, created by helix-ci-submit
#   scratch/<id>/spool/      helix-ci-fetch:helix-ci 2750 (request, input, facts)
#   scratch/<id>/job/        helix-ci 0700, the dispatcher's job files
#   scratch/<id>/record.json the dispatcher's record; submit copies it to
#                            results/<id>.json and removes scratch/<id>
let
  cfg = config.helix.ci;
  platform = config.helix.ci.platform;
  helix = import ../config/helix.nix;
  infernalnexus = import ../config/infernalnexus.nix;
  python = pkgs.python312;
  stateRoot = "/var/lib/helix-ci";
  scratch = "${stateRoot}/scratch";
  results = "${stateRoot}/results";
  jobDir = "${scratch}/%i/job";
  images = import ../ci/images.nix;
  recipes = images.job.config.helix.ciGuest.recipes;
  recipesJson = "${images.job}/recipes.json";

  # The job ceilings (owner decision D3: one worker, 4 cores, 4 GiB, idle
  # priority, external enforcement). CPUs 4-7 and their SMT siblings 12-15.
  vcpus = 4;
  guestMemoryMiB = 4096;
  memoryMax = 4608 * 1024 * 1024;
  allowedCPUs = "4-7,12-15";
  tasksMax = 64;
  # The host ceiling sits above the guest's own deadlines (boot, input
  # clone and the recipe timeout), so a guest-side timeout is still recorded
  # by the guest; the host ceiling catches a guest that stops cooperating.
  bootMarginSec = 300;
  runtimeFor = recipe: recipe.timeoutSec + bootMarginSec;
  probeRuntimeSec = 120;

  # The platform's job drop-in decides the job slice; the expected value is
  # read from it, so the two cannot drift apart.
  jobDropInName = "helix-ci-job-.service.d/zz-helix-ci-b-job.conf";
  jobSlice =
    let
      found = builtins.match ".*\nSlice=([^\n]+)\n.*" (platform.dropIns.${jobDropInName} or "");
    in
    if found == null then "missing-from-platform" else builtins.head found;

  templates = {
    job = name: "helix-ci-job-${name}@";
    probe = name: "helix-ci-job-probe-${name}@";
    guestprobe = "helix-ci-job-guestprobe@";
  };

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
      scratch
      results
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
    # The limits the kernel must actually enforce on the probe's own cgroup
    # (read from /sys/fs/cgroup inside the running unit), and the slice.
    cgroup = {
      slice = jobSlice;
      "memory.max" = toString memoryMax;
      "memory.swap.max" = "0";
      "pids.max" = toString tasksMax;
      "cpu.max" = "${toString (vcpus * 100000)} 100000";
      "cpuset.cpus.effective" = allowedCPUs;
    };
    # Containment: a child allocating this much must be OOM-killed inside the
    # unit, and no more than pids.max tasks may exist.
    exceed_memory_bytes = memoryMax + 1024 * 1024 * 1024;
    exceed_tasks = tasksMax + 32;
  };
  postureSpec = pkgs.writeText "helix-ci-posture.json" (builtins.toJSON posture);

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

  inaccessible = [
    "-/mnt"
    "-/media"
    "-/run/user"
    "-/home"
    "-${scratch}"
    "-${results}"
  ];
  bindPaths = [
    "/dev/kvm"
    "${jobDir}/result.raw:/job/result.raw"
    "${jobDir}/serial.log:/job/serial.log"
    "${jobDir}/console.log:/job/console.log"
  ];
  bindReadOnlyPaths = [
    "${jobDir}/input.raw:/job/input.raw"
    "${jobDir}/args:/job/args"
  ];

  # The single source of truth for the job sandbox (review M1, L3): every
  # job, probe and guest-probe template is built from it, and the dispatcher
  # checks the effective values before each launch (M5). Placement (slice),
  # admission, sleep and gaming conditions and the stop timeout come from the
  # platform's drop-ins.
  ciSandbox = runtimeSec: {
    Type = "simple";
    DynamicUser = true;
    SupplementaryGroups = [ "kvm" ];
    # PrivateUsers= stays off. DynamicUser already gives a fresh uid with no
    # capabilities; a private user namespace would add nothing to that while
    # leaving the kvm group unmapped inside it, so the one thing this unit
    # must reach would depend on how the kernel treats an unmapped
    # supplementary group. The confinement module defaults it on; this
    # overrides that default deliberately.
    PrivateUsers = false;
    # Devices: only /dev/kvm, bound into a private /dev.
    PrivateDevices = true;
    DevicePolicy = "closed";
    DeviceAllow = [ "/dev/kvm rw" ];
    BindPaths = bindPaths;
    BindReadOnlyPaths = bindReadOnlyPaths;
    # Network: none at all.
    PrivateNetwork = true;
    IPAddressDeny = "any";
    RestrictAddressFamilies = [ "AF_UNIX" ];
    # Filesystem: the confinement chroot holds only the launcher's closure
    # and the five job files; these keep the owner's and the CI state paths
    # out even if a future change widened the root.
    ProtectSystem = "strict";
    ProtectHome = true;
    InaccessiblePaths = inaccessible;
    # /tmp and /var/tmp on a private tmpfs, never the root disk; its pages
    # are charged to this unit's memory ceiling.
    PrivateTmp = "disconnected";
    PrivateIPC = true;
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
    # Resources, all outside the guest (the platform's helix-ci-job.slice
    # also caps memory at 4608M; the smaller ceiling wins).
    MemoryMax = toString memoryMax;
    MemorySwapMax = "0";
    CPUQuota = "${toString (vcpus * 100)}%";
    AllowedCPUs = allowedCPUs;
    CPUWeight = "idle";
    CPUSchedulingPolicy = "idle";
    Nice = 19;
    IOSchedulingClass = "idle";
    TasksMax = tasksMax;
    # An OOM kill inside the unit does not stop the unit: the VMM is a single
    # process, so an OOM kill ends it either way, and the posture probe must
    # survive its own containment test (a child allocating past the ceiling)
    # to report it. systemd's default, stop, would end the probe first.
    OOMPolicy = "continue";
    RuntimeMaxSec = runtimeSec;
    TimeoutStopSec = 5;
    LimitCORE = 0;
    LimitFSIZE = "64M";
    LimitNOFILE = 1024;
    # Logs (L4, M12).
    StandardOutput = "journal";
    StandardError = "journal";
    # No journald sockets in the chroot. systemd 257+ bind-mounts them by
    # default whenever MountAPIVFS=yes, or PrivateDevices=yes with a
    # RootDirectory= (both true here), which made /run/systemd listable and
    # /run/systemd/journal/stdout connectable from the VMM: the posture
    # probe's first real run caught both (2026-12-23). stdout and stderr still
    # reach the journal, because systemd connects them before entering the
    # namespace.
    BindLogSockets = false;
    LogRateLimitIntervalSec = "30s";
    LogRateLimitBurst = 200;
    LogLevelMax = "notice";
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
      unitConfig.CollectMode = "inactive";
      serviceConfig = ciSandbox runtimeSec // {
        ExecStart = "${launcher name image}";
        Environment = lib.optional probe "HELIX_CI_PROBE=1";
      };
    };

  # The values the dispatcher requires `systemctl show` to report (M5). "%i"
  # in a value is the instance being checked.
  # The platform's admission unit for this instance: the job requires it and
  # is ordered after it, so no job starts unadmitted (M5 checks the wiring).
  admitUnit = "${platform.admitTemplate}%p:%i.service";
  expectedFor = name: image: runtimeSec: {
    Requires = {
      kind = "includes";
      value = [ admitUnit ];
    };
    After = {
      kind = "includes";
      value = [ admitUnit ];
    };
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
      value = toString tasksMax;
    };
    OOMPolicy = {
      kind = "eq";
      value = "continue";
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
    BindLogSockets = {
      kind = "eq";
      value = "no";
    };
    PrivateDevices = {
      kind = "eq";
      value = "yes";
    };
    PrivateNetwork = {
      kind = "eq";
      value = "yes";
    };
    # systemd 262 reports PrivateTmp as a boolean ("yes") and the full
    # setting in PrivateTmpEx; check both.
    PrivateTmp = {
      kind = "eq";
      value = "yes";
    };
    PrivateTmpEx = {
      kind = "eq";
      value = "disconnected";
    };
    IPAddressDeny = {
      kind = "deny-all";
      value = "any";
    };
    RestrictAddressFamilies = {
      kind = "eq";
      value = "AF_UNIX";
    };
    RestrictNamespaces = {
      kind = "eq";
      value = "yes";
    };
    SystemCallFilter = {
      kind = "syscall-allowlist";
      value = [
        "mount"
        "umount2"
        "pivot_root"
        "kexec_load"
        "init_module"
        "finit_module"
        "delete_module"
        "reboot"
        "swapon"
        "ptrace"
        "bpf"
        "perf_event_open"
        "open_by_handle_at"
      ];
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
      value = jobSlice;
    };
    BindPaths = {
      kind = "binds";
      value = map (entry: builtins.head (lib.splitString ":" entry)) bindPaths;
    };
    BindReadOnlyPaths = {
      # The confinement chroot also binds the launcher's closure, read-only;
      # any other source must be a store path.
      kind = "binds-plus-store";
      value = map (entry: builtins.head (lib.splitString ":" entry)) bindReadOnlyPaths;
    };
    InaccessiblePaths = {
      kind = "includes";
      value = map (lib.removePrefix "-") inaccessible;
    };
    ExecStart = {
      kind = "contains";
      value = "${launcher name image}";
    };
  };

  services =
    lib.concatMapAttrs (name: recipe: {
      ${templates.job name} = jobTemplate {
        description = "Helix CI job ${name} %i (Cloud Hypervisor, no network)";
        inherit name;
        image = images.job;
        runtimeSec = runtimeFor recipe;
      };
      ${templates.probe name} = jobTemplate {
        description = "Helix CI posture probe in the ${name} job template %i";
        inherit name;
        image = images.job;
        runtimeSec = runtimeFor recipe;
        probe = true;
      };
    }) recipes
    // {
      ${templates.guestprobe} = jobTemplate {
        description = "Helix CI guest-root probe %i (SVM hidden, reset ends the VMM)";
        name = "svm-probe";
        image = images.probe;
        runtimeSec = probeRuntimeSec;
      };
    };

  # Expected properties, by template name.
  expected =
    lib.concatMapAttrs (name: recipe: {
      ${templates.job name} = expectedFor name images.job (runtimeFor recipe);
      ${templates.probe name} = expectedFor name images.job (runtimeFor recipe);
    }) recipes
    // {
      ${templates.guestprobe} = expectedFor "svm-probe" images.probe probeRuntimeSec;
    };
  runtimeSeconds = lib.mapAttrs (_: runtimeFor) recipes // {
    svm-probe = probeRuntimeSec;
  };

  ciConfig = pkgs.writeText "helix-ci-config.json" (
    builtins.toJSON {
      inherit scratch results;
      recipes = recipesJson;
      systemctl = "${config.systemd.package}/bin/systemctl";
      platform = platform.command;
      inherit (platform) admitTemplate;
      gamingPath = "/run/helix-resources/gaming";
      inherit bootMarginSec expected;
      units = {
        job = lib.mapAttrs (name: _: templates.job name) recipes;
        probe = lib.mapAttrs (name: _: templates.probe name) recipes;
        inherit (templates) guestprobe;
      };
      images = {
        job = "${images.job}";
        probe = "${images.probe}";
      };
    }
  );

  # Trusted host units: bounded, no network, no owner paths (review H2). The
  # platform drop-in places them in helix-ci.slice and gates their start.
  hostUnit = {
    Type = "oneshot";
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
      [ "@cloudHypervisor@" "@recipes@" "@python@" ]
      [
        "${pkgs.cloud-hypervisor}/bin/cloud-hypervisor"
        (lib.concatStringsSep " " (builtins.attrNames recipes))
        "${python}/bin/python3"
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
          jobSlice
          launcher
          posture
          postureSpec
          recipes
          runtimeSeconds
          services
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
        assertion = platform.enable;
        message = "helix.ci runs on the Helix CI host platform (helix.ci.platform.enable): its slices, admission, storage and recovery.";
      }
      {
        assertion = config.security.polkit.enable;
        message = "helix.ci's dispatcher starts job units through a polkit rule (security.polkit.enable).";
      }
      {
        assertion = builtins.all (name: !(lib.hasPrefix "probe-" name || name == "guestprobe")) (
          builtins.attrNames recipes
        );
        message = "A Helix CI recipe name collides with the probe templates (probe-*, guestprobe).";
      }
      {
        assertion = jobSlice != "missing-from-platform";
        message = "The Helix CI platform's job drop-in no longer sets Slice=; the launcher's expected slice is read from it.";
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

    systemd.services = services // {
      "helix-ci-fetch@" = {
        description = "Helix CI: verify submitted input %i (bounded, no network)";
        path = [ pkgs.gitMinimal ];
        serviceConfig = hostUnit // {
          User = "helix-ci-fetch";
          Group = "helix-ci-fetch";
          SupplementaryGroups = [ "helix-ci" ];
          MemoryMax = "1G";
          # RuntimeMaxSec= is ignored for oneshot units (systemd-analyze
          # verify says so); a oneshot's run is bounded by TimeoutStartSec=.
          TimeoutStartSec = 300;
          LimitFSIZE = "1G";
          ReadWritePaths = [ "${scratch}/%i/spool" ];
          ExecStart = "${python}/bin/python3 -I -B ${hostScripts}/helix-ci-fetch.py --recipes ${recipesJson} --spool ${scratch}/%i/spool";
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
          ReadWritePaths = [ "${scratch}/%i" ];
          ExecStart = "${python}/bin/python3 -I -B ${hostScripts}/helix-ci-dispatch.py --config ${ciConfig} %i";
        };
      };
    };

    # The dispatcher (and nothing else) may start and stop job-template
    # instances whose names it generated, and clear the failed state of a
    # refused admission unit for one of them; it cannot touch any other unit
    # or verb. (A job's start pulls in its admission unit as a dependency;
    # that needs no rule of its own.)
    security.polkit.extraConfig = ''
      polkit.addRule(function(action, subject) {
        if (action.id == "org.freedesktop.systemd1.manage-units" && subject.user == "helix-ci") {
          var unit = action.lookup("unit");
          var verb = action.lookup("verb");
          if (unit && /^helix-ci-job-[a-z0-9-]+@[0-9a-f]{32}\.service$/.test(unit)
              && (verb == "start" || verb == "stop")) {
            return polkit.Result.YES;
          }
          if (unit && /^helix-ci-admit@helix-ci-job-[a-z0-9-]+:[0-9a-f]{32}\.service$/.test(unit)
              && verb == "reset-failed") {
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
