context:
let
  inherit (context) config lib;
  # The production configuration with the CI platform enabled and the given
  # prerequisites forced.
  withPlatform =
    {
      enable ? true,
      resources ? true,
      host ? "a",
    }:
    (import <nixpkgs/nixos> {
      configuration =
        { lib, ... }:
        {
          imports = [ ../../configuration.nix ];
          helix = {
            # The platform on its own: the launcher (enabled in production)
            # has its own invariant, tests/invariants/helix-ci.nix.
            ci.enable = lib.mkForce false;
            ci.platform = {
              enable = lib.mkForce enable;
              storage.host = lib.mkForce host;
            };
            resources.enable = lib.mkForce resources;
          };
        };
    }).config;
  enabled = withPlatform { };
  # The platform forced off: the arbiter and hamComp must then be exactly as
  # before the platform existed.
  disabled = withPlatform { enable = false; };
  refused =
    cfg:
    map (a: a.message) (
      builtins.filter (a: !a.assertion && lib.hasPrefix "helix.ci.platform" a.message) cfg.assertions
    );
  names = needle: messages: builtins.any (lib.hasInfix needle) messages;

  owner = (import ../../config/helix.nix).user;
  mountPoint = "/var/lib/helix-ci";
  image = "/mnt/helix_ssd_a/.helix-ci-scratch.img";
  arbiterStart = cfg: cfg.systemd.services.helix-resource-arbiter.serviceConfig.ExecStart;
  ciServices =
    cfg:
    lib.filterAttrs (
      name: _: lib.hasPrefix "helix-ci-" name || lib.hasPrefix "helix-cistore-" name
    ) cfg.systemd.services;
  ciMounts = cfg: builtins.filter (m: m.where == mountPoint) cfg.systemd.mounts;

  dropIns = enabled.helix.ci.platform.dropIns;
  platform = dropIns."helix-ci-.service.d/zz-helix-ci-a-platform.conf";
  job = dropIns."helix-ci-job@.service.d/zz-helix-ci-b-job.conf";
  lines = text: lib.splitString "\n" text;
  hasLine = text: line: builtins.elem line (lines text);
  services = enabled.systemd.services;
  creator = services.helix-cistore-image;
  recover = services.helix-cistore-recover;
  resume = services.helix-cistore-resume;
  mount = builtins.head (ciMounts enabled);
  sleepTargets = [
    "suspend.target"
    "hibernate.target"
    "hybrid-sleep.target"
    "suspend-then-hibernate.target"
  ];
  everyCiText = lib.concatStrings (
    builtins.attrValues dropIns
    ++ lib.mapAttrsToList (_: s: builtins.toJSON s.serviceConfig) (ciServices enabled)
  );
in
# ---- Production: on (the owner's activation), and exactly the enabled
# evaluation checked below.
assert config.helix.ci.platform.enable;
assert config.helix.resources.preemptibleSlices == enabled.helix.resources.preemptibleSlices;
assert arbiterStart config == arbiterStart enabled;
assert config.systemd.slices.helix-ci.sliceConfig == enabled.systemd.slices.helix-ci.sliceConfig;
assert
  map (m: {
    inherit (m)
      what
      where
      type
      options
      ;
  }) (ciMounts config) == map (m: {
    inherit (m)
      what
      where
      type
      options
      ;
  }) (ciMounts enabled);
assert config.helix.ci.platform.dropIns == enabled.helix.ci.platform.dropIns;
# ---- Off: nothing about the arbiter or hamComp changes.
assert disabled.helix.resources.preemptibleSlices == [ ];
assert !(disabled.systemd.slices ? helix-ci);
assert ciServices disabled == { };
assert ciMounts disabled == [ ];
# Byte-compatible: with the platform off, the arbiter command line is exactly
# what it was.
assert lib.hasSuffix "/bin/helix-resources daemon --owner ${owner} --worker --compile" (
  arbiterStart disabled
);
assert !(lib.hasInfix "--preempt-slice" (arbiterStart disabled));
assert builtins.isString disabled.systemd.services.hamcomp-compile.serviceConfig.ExecCondition;

# ---- Enabled: every prerequisite holds and nothing in this module refuses.
assert refused enabled == [ ];
assert names "gaming arbiter" (
  refused (withPlatform {
    resources = false;
  })
);
assert names "data SSD" (
  refused (withPlatform {
    host = "z";
  })
);

# Gaming always wins: the arbiter stops the whole slice, without waiting.
assert enabled.helix.resources.preemptibleSlices == [ "helix-ci.slice" ];
assert lib.hasSuffix " --worker --compile --preempt-slice helix-ci.slice" (arbiterStart enabled);

# External enforcement (owner decision D3): 4 cores, idle priority, no swap.
assert
  enabled.systemd.slices.helix-ci.sliceConfig == {
    MemoryMax = "7G";
    MemorySwapMax = "0";
    ManagedOOMMemoryPressure = "kill";
    CPUQuota = "400%";
    CPUWeight = "idle";
    AllowedCPUs = "4-7,12-15";
    TasksMax = 512;
  };

# Drop-ins: installed as a package, under distinct file names (systemd merges
# drop-ins by name, so a shared name would let one replace the other).
assert
  builtins.attrNames dropIns == [
    "helix-ci-.service.d/zz-helix-ci-a-platform.conf"
    "helix-ci-admit@.service.d/zz-helix-ci-c-admit.conf"
    "helix-ci-job-.service.d/zz-helix-ci-b-job.conf"
    "helix-ci-job@.service.d/zz-helix-ci-b-job.conf"
  ];
assert dropIns."helix-ci-job-.service.d/zz-helix-ci-b-job.conf" == job;
# They sort after any launcher drop-in, NixOS's overrides.conf included.
assert builtins.all (path: lib.hasPrefix "zz-helix-ci-" (baseNameOf path)) (
  builtins.attrNames dropIns
);
assert builtins.any (
  package: (package.name or "") == "helix-ci-platform-dropins"
) enabled.systemd.packages;
# Every CI service: suspend (M6), storage (M7), gaming, recovery order, slice, stop.
assert hasLine platform "Conflicts=sleep.target";
assert hasLine platform "Before=sleep.target";
assert hasLine platform "RequiresMountsFor=${mountPoint}";
assert hasLine platform "ConditionPathIsMountPoint=${mountPoint}";
assert hasLine platform "ConditionPathExists=!/run/helix-resources/gaming";
assert hasLine platform "After=helix-cistore-recover.service helix-cistore-resume.service";
assert hasLine platform "Slice=helix-ci.slice";
assert hasLine platform "TimeoutStopSec=5";
assert hasLine platform "SendSIGKILL=yes";
# Every job: root admission with the owner's policy, in its own unconfined
# unit that the job Requires and follows. Never an ExecCondition on the job:
# systemd spawns that inside the job's confinement chroot, where the helper
# does not exist, and silently skips the start.
assert hasLine job "After=helix-resource-arbiter.service";
# One admission per job unit (prefix and instance), never shared by two
# templates on one instance.
assert hasLine job "Requires=helix-ci-admit@%p:%i.service";
assert hasLine job "After=helix-ci-admit@%p:%i.service";
# The admit unit is never skipped: its drop-in clears the platform's
# conditions (a skipped Requires= dependency counts as started), and sorts
# after the platform drop-in so the reset applies.
assert hasLine dropIns."helix-ci-admit@.service.d/zz-helix-ci-c-admit.conf" "ConditionPathExists=";
assert
  builtins.filter (l: lib.hasPrefix "Condition" l || lib.hasPrefix "Assert" l) (
    lines dropIns."helix-ci-admit@.service.d/zz-helix-ci-c-admit.conf"
  ) == [ "ConditionPathExists=" ];
assert "zz-helix-ci-a-platform.conf" < "zz-helix-ci-c-admit.conf";
assert !(builtins.any (lib.hasPrefix "ExecCondition") (lines job));
assert enabled.helix.ci.platform.admitTemplate == "helix-ci-admit@";
assert
  let
    admitUnit = enabled.systemd.services."helix-ci-admit@";
    sc = admitUnit.serviceConfig;
  in
  sc.Type == "oneshot"
  && sc.RemainAfterExit
  && admitUnit.unitConfig.StopWhenUnneeded
  && !(sc ? ExecCondition)
  && !(sc ? RootDirectory)
  && !(builtins.any (lib.hasPrefix "Condition") (builtins.attrNames admitUnit.unitConfig))
  && !(builtins.any (lib.hasPrefix "Assert") (builtins.attrNames admitUnit.unitConfig))
  # Root, so pin what keeps it small: no capabilities, no new privileges, no
  # network (review of #260).
  && sc.CapabilityBoundingSet == ""
  && sc.NoNewPrivileges
  && sc.PrivateNetwork
  && sc.IPAddressDeny == "any"
  && sc.RestrictAddressFamilies == [ "AF_UNIX" ]
  && !(sc ? User)
  && !(sc ? AmbientCapabilities)
  # Admission reads its own mountinfo for the scratch mount: nothing may
  # remount /var/lib/helix-ci for it ("strict", ReadOnlyPaths, binds).
  && sc.ProtectSystem == "full"
  # --settle-sec 40 (pinned in ExecStart below) must finish well inside the
  # start timeout, so a refusal is logged before systemd kills the unit: 40 s
  # plus a last attempt whose arbiter query can take 30 s. The dispatcher's
  # ADMIT_WAIT_MAX (105 s) is above it.
  && sc.TimeoutStartSec == 75
  && !(sc ? ReadOnlyPaths)
  && !(sc ? ReadWritePaths)
  && !(sc ? BindPaths)
  && !(sc ? BindReadOnlyPaths)
  && !(sc ? TemporaryFileSystem)
  && !(admitUnit.confinement.enable or false)
  &&
    sc.ExecStart == (
      "${enabled.helix.ci.platform.command} admit --job %i"
      + " --arbiter ${enabled.helix.resources.command} --workers 1 --mem-available-mib 12800"
      + " --psi-memory-full 1 --psi-cpu-some 40 --scratch-free-gib 2 --root-free-gib 16 --settle-sec 40"
    );
# The admission unit is a `helix-ci-` unit, so the platform drop-in (slice,
# gaming, storage, sleep) reaches it; it is not a `helix-ci-job` unit, so the
# job drop-in (which would make it require itself) does not.
assert lib.hasPrefix "helix-ci-" enabled.helix.ci.platform.admitTemplate;
assert !(lib.hasPrefix "helix-ci-job" enabled.helix.ci.platform.admitTemplate);
# The owner's 4 GiB per job is a ceiling: jobs run in a child slice capped at
# 4608M per worker (one worker), inside the 7G slice. The job drop-in sets no
# unit MemoryMax, so a stricter launcher value still applies.
assert hasLine job "Slice=helix-ci-job.slice";
assert hasLine job "MemorySwapMax=0";
assert !(builtins.any (lib.hasPrefix "MemoryMax=") (lines job));
assert
  enabled.systemd.slices.helix-ci-job.sliceConfig == {
    MemoryMax = "4608M";
    MemorySwapMax = "0";
  };
# No sleep inhibitor and no wake timer anywhere in the platform.
assert !(lib.hasInfix "systemd-inhibit" everyCiText);
assert !(lib.hasInfix "--what=" everyCiText);
assert !(lib.hasInfix "WakeSystem" everyCiText);
assert
  builtins.filter (name: lib.hasPrefix "helix-ci" name) (builtins.attrNames enabled.systemd.timers)
  == [ ];

# Storage (M7): one fixed image on helix_ssd_a, mounted only as a dependency.
assert builtins.length (ciMounts enabled) == 1;
assert mount.what == image;
assert mount.type == "ext4";
assert mount.options == "loop,noatime,nosuid,nodev,noexec";
assert mount.requires == [ "helix-cistore-image.service" ];
assert mount.unitConfig.ConditionPathExists == image;
assert mount.unitConfig.RequiresMountsFor == "/mnt/helix_ssd_a";
assert (mount.wantedBy or [ ]) == [ ];
# No ordering cycle with local-fs.target: the image service runs after
# basic.target, so the mount must not take the default Before=local-fs.target.
assert mount.unitConfig.DefaultDependencies == false;
assert mount.conflicts == [ "umount.target" ] && mount.before == [ "umount.target" ];
assert
  !(builtins.elem "local-fs.target" (
    (mount.before or [ ]) ++ (mount.wantedBy or [ ]) ++ (mount.requiredBy or [ ])
  ));
# Never fstab, never nofail, never an automount: an autofs stub would satisfy
# ConditionPathIsMountPoint with the image absent.
assert !(enabled.fileSystems ? ${mountPoint});
assert builtins.filter (a: a.where == mountPoint) enabled.systemd.automounts == [ ];
assert !(lib.hasInfix "nofail" mount.options);
# Nothing (tmpfiles included) creates paths under the mount point; on an
# unmounted image they would land on the root disk.
assert !(builtins.any (lib.hasInfix mountPoint) enabled.systemd.tmpfiles.rules);
# Created once, at the owner's fixed size, keeping hamComp's reserve.
assert
  creator.serviceConfig.ExecStart
  == "${enabled.helix.ci.platform.command} create-image --host-mount /mnt/helix_ssd_a --size-gib 16 --margin-gib 2 --pending-image /mnt/helix_ssd_a/.hamcomp-workspace.img --pending-gib ${toString enabled.helix.hamcomp.workspace.initialGiB}";
assert creator.unitConfig.ConditionPathIsMountPoint == "/mnt/helix_ssd_a";
assert builtins.elem "helix-hamcomp-workspace-image.service" creator.after;
assert creator.serviceConfig.ReadWritePaths == [ "/mnt/helix_ssd_a" ];
# Housekeeping runs at idle priority, without device nodes.
assert builtins.all
  (
    s:
    s.serviceConfig.CPUSchedulingPolicy == "idle"
    && s.serviceConfig.Nice == 19
    && s.serviceConfig.IOSchedulingClass == "idle"
    && s.serviceConfig.PrivateDevices
  )
  [
    creator
    recover
    resume
  ];

# Recovery: at boot (kept active, so a failure is visible and refuses
# admission) and after every resume; outside the helix-ci- prefix so it runs
# when CI cannot.
assert recover.wantedBy == [ "multi-user.target" ];
assert recover.serviceConfig.RemainAfterExit;
assert lib.hasSuffix " recover --cause boot" recover.serviceConfig.ExecStart;
assert resume.wantedBy == sleepTargets;
assert builtins.all (target: builtins.elem target resume.after) sleepTargets;
assert !resume.serviceConfig.RemainAfterExit;
assert lib.hasSuffix " recover --cause resume" resume.serviceConfig.ExecStart;
assert builtins.all
  (
    s:
    s.unitConfig.ConditionPathIsMountPoint == mountPoint
    && s.unitConfig.RequiresMountsFor == mountPoint
    && s.serviceConfig.ReadWritePaths == [ mountPoint ]
    && s.serviceConfig.MemorySwapMax == "0"
  )
  [
    recover
    resume
  ];
assert
  builtins.filter (name: lib.hasPrefix "helix-ci-" name) (builtins.attrNames (ciServices enabled))
  == [ "helix-ci-admit@" ];

# Mutual exclusion with hamComp's compile, in both directions.
assert
  services.hamcomp-compile.serviceConfig.ExecCondition == [
    "+${enabled.helix.resources.command} admit"
    "+${enabled.helix.ci.platform.command} compile-gate"
  ];
true
