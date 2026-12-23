# Helix CI host platform (Operation Captive Power, increment 3): the slice CI
# runs in, gaming preemption, suspend safety, recovery and bounded scratch
# storage. The launcher (the `helix-ci-job@.service` template) and the
# dispatcher are separate modules; this one attaches to them by name, through
# systemd drop-ins, so it composes with whatever they declare:
#
# - every `helix-ci-*.service` (a dash-prefix drop-in, which systemd applies to
#   every unit whose name starts `helix-ci-`, template instances included)
#   runs in helix-ci.slice, conflicts with sleep.target, is SIGKILLed 5 s into a stop and
#   cannot start unless the scratch image is mounted at /var/lib/helix-ci or
#   while the owner is gaming;
# - every job (`helix-ci-job@` and any per-recipe `helix-ci-job-<recipe>@`)
#   also Requires, and is ordered after, its own `helix-ci-admit@<prefix>:<instance>`:
#   an unconfined root oneshot that runs the admission check, with the
#   platform's conditions cleared (a skipped dependency counts as started). It is not an
#   ExecCondition of the job: systemd 262 spawns even a `+` ExecCondition
#   inside the job's mount namespace and confinement chroot, where the helper
#   does not exist, and treats the spawn failure as a silent skip.
#
# Owner decision D3 (2026-12-23): one worker, 4 cores, 4 GiB, idle priority,
# external resource enforcement, unconditional gaming preemption, no sleep
# inhibitor, clean recovery after suspension. Disabled by default; activation
# is the owner's command. See docs/helix-ci.md.
{
  config,
  lib,
  pkgs,
  utils,
  ...
}:

let
  cfg = config.helix.ci.platform;
  helix = import ../config/helix.nix;
  hostSsd = lib.findFirst (ssd: ssd.id == cfg.storage.host) null helix.ssds;
  # An unknown host is refused by the assertion below; this only keeps the
  # rest of the module evaluable so the assertion, not a null error, reports it.
  hostMount = if hostSsd == null then "/mnt/unknown-helix-ssd" else hostSsd.mountPoint;
  hostMountUnit = "${utils.escapeSystemdPath hostMount}.mount";
  mountPoint = "/var/lib/helix-ci";
  image = "${hostMount}/.helix-ci-scratch.img";
  # The owner's fixed size. The filesystem is the hard ceiling on everything
  # CI writes; it is never grown.
  sizeGiB = 16;
  workers = 1;
  hamcompWorkspace = config.helix.hamcomp.workspace;
  sharesHamcompHost = hamcompWorkspace.enable && hamcompWorkspace.host == cfg.storage.host;
  sleepTargets = [
    "suspend.target"
    "hibernate.target"
    "hybrid-sleep.target"
    "suspend-then-hibernate.target"
  ];

  tool = pkgs.writeShellApplication {
    name = "helix-ci-platform";
    runtimeInputs = [
      pkgs.python3
      pkgs.systemd
      pkgs.e2fsprogs
    ];
    text = ''
      exec python3 ${../scripts/helix-ci-platform.py} --mount ${mountPoint} --image ${lib.escapeShellArg image} "$@"
    '';
  };

  # Admission policy, visible here rather than as script defaults. These are
  # start conditions, not enforcement: the slice and per-unit cgroup caps are
  # the enforcement. MemAvailable 12.5 GiB covers a full 7 GiB slice and
  # leaves 5.5 GiB. That is not enough for nix-daemon to grow all the way to
  # its 12 GiB cap from idle, so a job is deferred outright while nix-daemon
  # is above its MemoryHigh, and the cgroup caps plus systemd-oomd (which
  # kills inside helix-ci.slice under pressure) are the backstop.
  admitTemplate = "helix-ci-admit@";
  admitCommand = lib.concatStringsSep " " [
    "${tool}/bin/helix-ci-platform admit --job %i"
    "--arbiter ${config.helix.resources.command}"
    "--workers ${toString workers}"
    "--mem-available-mib 12800"
    "--psi-memory-full 1"
    "--psi-cpu-some 40"
    "--scratch-free-gib 2"
    "--root-free-gib 16"
    # The pressure averages (avg10) decay over seconds: a job's VM leaves a
    # spike behind it that would refuse the next job started straight after.
    # Admission waits up to 40 s for a pressure refusal to clear (re-running
    # every check), inside the admit unit's 75 s TimeoutStartSec (40 s, plus
    # one more attempt whose arbiter query may take its full 30 s); any other
    # refusal is immediate.
    "--settle-sec 40"
  ];

  # The drop-in text lives in services/helix-ci-platform/*.conf, where
  # tests/test-helix-ci-platform.py also renders it for `systemd-analyze verify`
  # (a misspelt directive is otherwise ignored with only a warning).
  render = file: builtins.replaceStrings [ "@mountPoint@" ] [ mountPoint ] (builtins.readFile file);
  # `helix-ci-.service.d/` is read for every unit named `helix-ci-...`, so later
  # CI units (fetch, dispatch, broker, report) are covered without a list.
  platformDropIn = render ./helix-ci-platform/platform.conf;
  jobDropIn = render ./helix-ci-platform/job.conf;
  admitDropIn = render ./helix-ci-platform/admit.conf;
  dropIns = {
    # Names start `zz-` so they sort after the launcher's own drop-ins
    # (including NixOS's overrides.conf): systemd applies drop-ins in file-name
    # order across all directories, and the last assignment of a setting wins.
    # `a-` before `b-`: the job file's Slice= must replace the platform's.
    "helix-ci-.service.d/zz-helix-ci-a-platform.conf" = platformDropIn;
    # A different file name: systemd merges drop-ins by name, so a job drop-in
    # with the platform's name would replace the one above.
    "helix-ci-job@.service.d/zz-helix-ci-b-job.conf" = jobDropIn;
    # Per-recipe templates (`helix-ci-job-<recipe>@`), if the launcher uses them.
    "helix-ci-job-.service.d/zz-helix-ci-b-job.conf" = jobDropIn;
    # The admission unit: `c-` sorts after the platform file, so its condition
    # reset clears the platform's conditions for this unit only.
    "helix-ci-admit@.service.d/zz-helix-ci-c-admit.conf" = admitDropIn;
  };
  dropInPackage = pkgs.runCommand "helix-ci-platform-dropins" { } (
    lib.concatStrings (
      lib.mapAttrsToList (path: text: ''
        install -Dm444 ${pkgs.writeText "helix-ci-dropin.conf" text} "$out/etc/systemd/system/${path}"
      '') dropIns
    )
  );

  # Root, never reads a job-written file, bounded, offline.
  recoveryService = cause: extra: {
    description = "Helix CI: cancel jobs interrupted by ${
      if cause == "boot" then "a reboot" else "suspend"
    } and clean scratch";
    after = [ "${utils.escapeSystemdPath mountPoint}.mount" ] ++ (extra.after or [ ]);
    inherit (extra) wantedBy;
    unitConfig = {
      RequiresMountsFor = mountPoint;
      ConditionPathIsMountPoint = mountPoint;
    };
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = extra.remain or false;
      ExecStart = "${tool}/bin/helix-ci-platform recover --cause ${cause}";
      TimeoutStartSec = 120;
      MemoryMax = "256M";
      MemorySwapMax = "0";
      ProtectSystem = "strict";
      ReadWritePaths = [ mountPoint ];
      ProtectHome = true;
      PrivateTmp = true;
      PrivateNetwork = true;
      # Recovery touches only files on the mounted image; no device node.
      PrivateDevices = true;
      NoNewPrivileges = true;
      LimitCORE = 0;
      # Background housekeeping: idle CPU and I/O class. The I/O class is not
      # enforced on Helix's `none` scheduler; it claims nothing.
      CPUSchedulingPolicy = "idle";
      Nice = 19;
      IOSchedulingClass = "idle";
    };
  };
in
{
  options.helix.ci.platform = {
    enable = lib.mkEnableOption "the Helix CI host platform: slice, gaming preemption, suspend safety, recovery and scratch storage";
    storage.host = lib.mkOption {
      type = lib.types.str;
      default = "a";
      description = ''
        Data SSD (an id from config/helix.nix) that holds the fixed 16 GiB
        scratch image. helix_ssd_a: a SATA SSD separate from the root NVMe
        (nix-daemon, the desktop) and from games_nvme, so CI I/O, which the
        `none` scheduler does not prioritise, never shares a device with the
        system or a game; it had about 129 GiB free against hamComp's 92 GiB
        reserve on 2026-12-23. The image is created only if hamComp's reserve
        (max(10%, 50 GiB)) plus a 2 GiB margin still holds afterwards. If the
        disk is absent, CI does not run; nothing falls back to the root disk.
      '';
    };
    command = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      default = "${tool}/bin/helix-ci-platform";
      description = "The platform helper. Jobs are started only with `start INSTANCE` (--job-mode=fail).";
    };
    admitTemplate = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      default = admitTemplate;
      description = "The admission unit template every job unit Requires (`<template><job prefix>:<instance>.service`).";
    };
    dropIns = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      internal = true;
      readOnly = true;
      default = dropIns;
      description = "The systemd drop-ins this module installs, by path below /etc/systemd/system (for invariants).";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = config.helix.resources.enable;
        message = "helix.ci.platform runs only under the Helix gaming arbiter (helix.resources.enable).";
      }
      {
        assertion = hostSsd != null;
        message = "helix.ci.platform.storage.host must name a data SSD declared in config/helix.nix.";
      }
    ];

    # Gaming always wins: the arbiter stops the whole slice, without waiting.
    helix.resources.preemptibleSlices = [ "helix-ci.slice" ];

    environment.systemPackages = [ tool ];

    systemd = {
      packages = [ dropInPackage ];

      slices = {
        # External enforcement for everything CI runs, the outer ceiling. The
        # per-unit ceilings sum to 6.375 GiB: one job 4.5 GiB (4608M, the
        # helix-ci-job.slice ceiling) plus the planned host units, broker
        # 128M, dispatch 512M, fetch 1G and report 256M (1.875 GiB). 7G leaves
        # 0.625 GiB of slack, so it bites only if a unit's ceiling is missing.
        helix-ci = {
          description = "Helix CI (stopped whenever the owner games)";
          sliceConfig = {
            MemoryMax = "7G";
            MemorySwapMax = "0";
            ManagedOOMMemoryPressure = "kill";
            CPUQuota = "400%";
            CPUWeight = "idle";
            AllowedCPUs = "4-7,12-15";
            TasksMax = 512;
          };
        };

        # Every job runs here (the job drop-in's Slice=), a child of
        # helix-ci.slice: the owner's 4 GiB per job as a cgroup ceiling that the
        # launcher can tighten with its own MemoryMax but never loosen.
        helix-ci-job = {
          description = "Helix CI jobs (4608M per worker, inside helix-ci.slice)";
          sliceConfig = {
            MemoryMax = "${toString (workers * 4608)}M";
            MemorySwapMax = "0";
          };
        };
      };

      services = {
        helix-cistore-image = {
          description = "Create the Helix CI fixed-size scratch image (once)";
          after = [
            hostMountUnit
          ]
          ++ lib.optional sharesHamcompHost "helix-hamcomp-workspace-image.service";
          wants = [ hostMountUnit ];
          unitConfig.ConditionPathIsMountPoint = hostMount;
          serviceConfig = {
            Type = "oneshot";
            RemainAfterExit = true;
            ExecStart = lib.concatStringsSep " " (
              [
                "${tool}/bin/helix-ci-platform create-image"
                "--host-mount ${hostMount}"
                "--size-gib ${toString sizeGiB}"
                "--margin-gib 2"
              ]
              ++ lib.optionals sharesHamcompHost [
                "--pending-image ${hostMount}/.hamcomp-workspace.img"
                "--pending-gib ${toString hamcompWorkspace.initialGiB}"
              ]
            );
            TimeoutStartSec = 900;
            MemoryMax = "512M";
            ProtectSystem = "strict";
            ReadWritePaths = [ hostMount ];
            ProtectHome = true;
            PrivateNetwork = true;
            # Allocation and mkfs work on a regular file through its descriptor;
            # the loop device is set up later by the mount unit (PID 1), so no
            # device node is needed here.
            PrivateDevices = true;
            NoNewPrivileges = true;
            CPUSchedulingPolicy = "idle";
            Nice = 19;
            IOSchedulingClass = "idle";
          };
        };

        # Admission for one job unit (instance `<job prefix>:<instance>`): the job unit Requires it and is
        # ordered after it. Root and deliberately unconfined (it reads host
        # state: /proc, cgroups, systemd, the arbiter's lease), so it never
        # shares the job's sandbox. Exit 1 fails this unit, and with it the
        # job's start. Admitted, it stays active and holds the job's
        # worker slot until the job no longer needs it (StopWhenUnneeded). Its
        # name starts `helix-ci-`, so the platform drop-in applies (the CI
        # slice, the scratch mount dependency, sleep conflict), except its
        # conditions, which the admit drop-in clears: a skipped admit unit
        # would count as started and let the job through.
        "${admitTemplate}" = {
          description = "Helix CI: admission for job %i";
          after = [ "helix-resource-arbiter.service" ];
          unitConfig.StopWhenUnneeded = true;
          serviceConfig = {
            Type = "oneshot";
            RemainAfterExit = true;
            ExecStart = admitCommand;
            TimeoutStartSec = 75;
            # The H2 ceilings every CI unit carries. Root without
            # capabilities is enough: everything admission reads is owned by
            # root or world-readable (the image, the arbiter's lease, /proc,
            # cgroups), and systemctl's queries need none.
            MemoryMax = "256M";
            MemorySwapMax = "0";
            TasksMax = 32;
            LimitCORE = 0;
            LimitFSIZE = "1M";
            CapabilityBoundingSet = "";
            NoNewPrivileges = true;
            # "full", not "strict": admission checks that the scratch image is
            # mounted read-write by reading this unit's own mountinfo, and
            # "strict" remounts /var/lib/helix-ci read-only in the unit's
            # namespace, so it would refuse every job (caught by the hardened
            # pre-deploy run, 2026-12-23). Nothing here may change how
            # /var/lib/helix-ci is mounted for this unit.
            ProtectSystem = "full";
            ProtectHome = true;
            ProtectProc = "invisible";
            PrivateTmp = "disconnected";
            PrivateNetwork = true;
            IPAddressDeny = "any";
            RestrictAddressFamilies = [ "AF_UNIX" ];
          };
        };

        # Once per boot, before any CI unit (they are ordered after it).
        # RemainAfterExit: a failed run is visible, and admission refuses on it.
        helix-cistore-recover = recoveryService "boot" {
          wantedBy = [ "multi-user.target" ];
          remain = true;
        };

        # After every resume (a unit wanted by a sleep target and ordered after
        # it runs once the machine wakes). No inhibitor, no wake timer.
        helix-cistore-resume = recoveryService "resume" {
          wantedBy = sleepTargets;
          after = sleepTargets;
        };

        # Mutual exclusion with hamComp's compile, in both directions.
        hamcomp-compile = lib.mkIf config.helix.hamcomp.compile.enable {
          serviceConfig.ExecCondition = [ "+${tool}/bin/helix-ci-platform compile-gate" ];
        };
      };

      # No fstab entry and no automount: an autofs stub would satisfy
      # ConditionPathIsMountPoint while the image is absent. The mount happens
      # only as a dependency of a CI unit or recovery, and a failure leaves
      # every CI unit unstartable.
      mounts = [
        {
          description = "Helix CI scratch (fixed-size loop image)";
          what = image;
          where = mountPoint;
          type = "ext4";
          options = "loop,noatime,nosuid,nodev,noexec";
          requires = [ "helix-cistore-image.service" ];
          after = [ "helix-cistore-image.service" ];
          # No default dependencies: a local mount is otherwise ordered
          # Before=local-fs.target, and the image service it follows is
          # After=basic.target, which is after local-fs.target. At boot systemd
          # broke that cycle by deleting the local-fs.target job. Nothing at
          # boot needs this mount; it keeps only the shutdown ordering.
          conflicts = [ "umount.target" ];
          before = [ "umount.target" ];
          unitConfig = {
            DefaultDependencies = false;
            RequiresMountsFor = hostMount;
            ConditionPathExists = image;
          };
        }
      ];
    };
  };
}
