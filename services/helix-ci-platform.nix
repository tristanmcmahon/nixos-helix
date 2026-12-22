# Helix CI host platform (Operation Captive Power, increment 3): the slice CI
# runs in, gaming preemption, suspend safety, recovery and bounded scratch
# storage. The launcher (the `helix-ci-job@.service` template) and the
# dispatcher are separate modules; this one attaches to them by name, through
# systemd drop-ins, so it composes with whatever they declare:
#
# - every `helix-ci-*.service` (a dash-prefix drop-in, which systemd applies to
#   every unit whose name starts `helix-ci-`, template instances included)
#   runs in helix-ci.slice, conflicts with sleep.target, stops within 5 s and
#   cannot start unless the scratch image is mounted at /var/lib/helix-ci or
#   while the owner is gaming;
# - every job (`helix-ci-job@` and any per-recipe `helix-ci-job-<recipe>@`)
#   also passes a root admission check before it starts.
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
  # the enforcement. MemAvailable 12.5 GiB leaves room for the 7 GiB slice and
  # for nix-daemon to grow towards its own cap without pushing the desktop
  # into swap; nix-daemon above its MemoryHigh defers a job outright.
  admitCommand = lib.concatStringsSep " " [
    "+${tool}/bin/helix-ci-platform admit --unit %n"
    "--arbiter ${config.helix.resources.command}"
    "--workers ${toString workers}"
    "--mem-available-mib 12800"
    "--psi-memory-full 1"
    "--psi-cpu-some 40"
    "--scratch-free-gib 2"
    "--root-free-gib 16"
  ];

  # The drop-in text lives in services/helix-ci-platform/*.conf, where
  # tests/test-helix-ci-platform.py also renders it for `systemd-analyze verify`
  # (a misspelt directive is otherwise ignored with only a warning).
  render =
    file:
    builtins.replaceStrings [ "@mountPoint@" "@admitCommand@" ] [ mountPoint admitCommand ] (
      builtins.readFile file
    );
  # `helix-ci-.service.d/` is read for every unit named `helix-ci-...`, so later
  # CI units (fetch, dispatch, broker, report) are covered without a list.
  platformDropIn = render ./helix-ci-platform/platform.conf;
  jobDropIn = render ./helix-ci-platform/job.conf;
  dropIns = {
    "helix-ci-.service.d/50-helix-ci-platform.conf" = platformDropIn;
    # A different file name: systemd merges drop-ins by name, so a job drop-in
    # called 50-helix-ci-platform.conf would replace the one above.
    "helix-ci-job@.service.d/51-helix-ci-admission.conf" = jobDropIn;
    # Per-recipe templates (`helix-ci-job-<recipe>@`), if the launcher uses them.
    "helix-ci-job-.service.d/51-helix-ci-admission.conf" = jobDropIn;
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
      NoNewPrivileges = true;
      LimitCORE = 0;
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

      # External enforcement for everything CI runs: the sum of the per-unit
      # ceilings (job 4.5 GiB, host units under 2 GiB) fits inside it, so it
      # bites only if a unit's own ceiling is missing.
      slices.helix-ci = {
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
            NoNewPrivileges = true;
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
          unitConfig = {
            RequiresMountsFor = hostMount;
            ConditionPathExists = image;
          };
        }
      ];
    };
  };
}
