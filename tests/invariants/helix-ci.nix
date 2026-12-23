# Helix CI launcher (Operation Captive Power, increment 2): evaluation-time
# invariants for the jailed job templates, the trusted host units and the
# generated values the dispatcher checks at run time (review M1, M5, M13,
# H2, H5, H7, L6), evaluated with the increment 3 host platform enabled as
# well, since the launcher runs on it. The dispatcher repeats the property
# check against `systemctl show` before every launch; this file pins the
# declaration and its composition with the platform's drop-ins.
context:
let
  inherit (context) config lib;
  infernalnexus = import ../../config/infernalnexus.nix;
  enabledSystem = import <nixpkgs/nixos> {
    configuration =
      { lib, ... }:
      {
        imports = [ ../../configuration.nix ];
        helix.ci = {
          enable = lib.mkForce true;
          platform.enable = lib.mkForce true;
        };
      };
  };
  # Production enables both (the owner's activation); its own evaluation is
  # then the one checked, so no second system (and guest image) evaluation
  # is needed. Should production turn them off, the forced one is used.
  enabled =
    if config.helix.ci.enable && config.helix.ci.platform.enable then config else enabledSystem.config;
  ci = enabled.helix.ci.package;
  platform = enabled.helix.ci.platform;
  services = enabled.systemd.services;
  # Shadow mode's units (increment 4) have their own invariant,
  # tests/invariants/helix-ci-shadow.nix: three of them need the network.
  ciUnits = lib.filterAttrs (
    name: _: lib.hasPrefix "helix-ci-" name && !(builtins.elem name enabled.helix.ci.shadow.units)
  ) services;
  recipeNames = builtins.attrNames ci.recipes;
  jobNames = map ci.templates.job recipeNames;
  probeNames = map ci.templates.probe recipeNames;
  vmmTemplates = jobNames ++ probeNames ++ [ ci.templates.guestprobe ];
  vmmSource = builtins.readFile ../../scripts/helix-ci-vmm.sh;
  count = needle: text: builtins.length (lib.splitString needle text) - 1;
  execStarts = lib.concatMap (unit: lib.toList (unit.serviceConfig.ExecStart or [ ])) (
    builtins.attrValues ciUnits
  );
  inherit (ci) posture expected;
  scratch = "/var/lib/helix-ci/scratch";
  # systemd applies `<prefix>-.service.d/` to every unit whose name, cut at a
  # dash, starts with that prefix: the platform's job drop-in must reach
  # every VMM template, probes included.
  jobDropIn = "helix-ci-job-.service.d/zz-helix-ci-b-job.conf";
  platformDropIn = "helix-ci-.service.d/zz-helix-ci-a-platform.conf";
  reachedBy = dropInDir: unit: lib.hasPrefix (lib.removeSuffix ".service.d" dropInDir) unit;
  failed = map (a: a.message) (builtins.filter (a: !a.assertion) enabled.assertions);
  # The exact job sandbox, per template.
  jobIsExact =
    name: runtime:
    let
      unit = services.${name};
      sc = unit.serviceConfig;
    in
    sc.DynamicUser
    && sc.SupplementaryGroups == [ "kvm" ]
    && !sc.PrivateUsers
    && sc.PrivateDevices
    && sc.DevicePolicy == "closed"
    && sc.DeviceAllow == [ "/dev/kvm rw" ]
    && sc.PrivateNetwork
    && sc.IPAddressDeny == "any"
    && sc.RestrictAddressFamilies == [ "AF_UNIX" ]
    && sc.ProtectProc == "invisible"
    && sc.ProcSubset == "pid"
    && sc.ProtectHome
    && sc.ProtectSystem == "strict"
    && builtins.all (path: builtins.elem path sc.InaccessiblePaths) [
      "-/mnt"
      "-/run/user"
      "-/home"
      "-${scratch}"
      "-/var/lib/helix-ci/results"
    ]
    # /tmp on a private tmpfs charged to the unit, never the root disk.
    && sc.PrivateTmp == "disconnected"
    && sc.PrivateIPC
    && sc.ProtectKernelTunables
    && sc.ProtectKernelModules
    && sc.ProtectKernelLogs
    && sc.ProtectControlGroups
    && sc.ProtectClock
    && sc.CapabilityBoundingSet == ""
    && sc.NoNewPrivileges
    && sc.RestrictNamespaces
    && sc.RestrictSUIDSGID
    && sc.SystemCallFilter == [ "@system-service" ]
    && sc.MemoryMax == toString (4608 * 1024 * 1024)
    && sc.MemorySwapMax == "0"
    && sc.CPUQuota == "400%"
    && sc.AllowedCPUs == "4-7,12-15"
    && sc.CPUWeight == "idle"
    && sc.CPUSchedulingPolicy == "idle"
    && sc.Nice == 19
    && sc.IOSchedulingClass == "idle"
    && sc.TasksMax == 64
    && sc.OOMPolicy == "continue"
    && sc.RuntimeMaxSec == runtime
    && sc.TimeoutStopSec == 5
    && sc.LimitCORE == 0
    && sc.LimitFSIZE == "64M"
    && sc.LogLevelMax == "notice"
    # No journald sockets bound into the chroot (systemd 257+ implies them).
    && sc.BindLogSockets == false
    # Placement, admission, sleep and gaming come from the platform alone.
    && !(sc ? Slice)
    && !(sc ? ExecCondition)
    && unit.confinement.enable
    && unit.confinement.mode == "full-apivfs"
    && unit.confinement.binSh == null
    && reachedBy "helix-ci-job-.service.d" name
    && reachedBy "helix-ci-.service.d" name
    # Exactly the five job files, each bound singly from the dispatcher's
    # directory for this instance (H6).
    &&
      sc.BindPaths == [
        "/dev/kvm"
        "${scratch}/%i/job/result.raw:/job/result.raw"
        "${scratch}/%i/job/serial.log:/job/serial.log"
        "${scratch}/%i/job/console.log:/job/console.log"
      ]
    &&
      sc.BindReadOnlyPaths == [
        "${scratch}/%i/job/input.raw:/job/input.raw"
        "${scratch}/%i/job/args:/job/args"
      ];
  withoutEnvironment = unit: builtins.removeAttrs unit.serviceConfig [ "Environment" ];
in
# On in production (the owner's activation); the production evaluation is
# the one checked below.
assert config.helix.ci.enable && config.helix.ci.platform.enable;
# Both increments enabled together evaluate, with no failed assertion.
assert lib.assertMsg (failed == [ ]) (builtins.concatStringsSep "; " failed);
# One helix-ci.slice and one helix-ci-job.slice, the platform's; the job
# slice the dispatcher expects is read from the platform's job drop-in.
assert enabled.systemd.slices.helix-ci-job.sliceConfig.MemoryMax == "4608M";
assert ci.jobSlice == "helix-ci-job.slice";
assert lib.hasInfix "\nSlice=${ci.jobSlice}\n" platform.dropIns.${jobDropIn};
# One job and one probe template per recipe, plus the guest-root probe, all
# named helix-ci-job-*, so the platform's job drop-in reaches every one and
# its start helper accepts every one.
assert
  lib.sort lib.lessThan (builtins.attrNames ciUnits) == lib.sort lib.lessThan (
    vmmTemplates
    ++ [
      "helix-ci-fetch@"
      "helix-ci-dispatch@"
      platform.admitTemplate
    ]
  );
# No confined CI unit may carry an ExecCondition, from its own config or a
# drop-in: systemd spawns it inside the confinement chroot, where nothing
# outside the unit's closure exists, and a spawn failure silently skips the
# start (the 2026-12-23 activation failure).
assert builtins.all (unit: !(unit.serviceConfig ? ExecCondition)) (
  builtins.filter (unit: unit.confinement.enable or false) (builtins.attrValues ciUnits)
);
assert builtins.all
  (text: !(builtins.any (lib.hasPrefix "ExecCondition") (lib.splitString "\n" text)))
  # Every platform drop-in: `helix-ci-.service.d` reaches the confined
  # fetch and dispatch units too.
  (builtins.attrValues platform.dropIns);
assert builtins.all (name: builtins.match "helix-ci-job(-[a-z0-9-]+)?@" name != null) vmmTemplates;
assert builtins.all (reachedBy "helix-ci-job-.service.d") vmmTemplates;
assert builtins.all (reachedBy "helix-ci-.service.d") (builtins.attrNames ciUnits);
assert platform.dropIns ? ${platformDropIn};
assert builtins.all (
  name: jobIsExact (ci.templates.job name) (ci.recipes.${name}.timeoutSec + 300)
) recipeNames;
assert builtins.all (
  name: jobIsExact (ci.templates.probe name) (ci.recipes.${name}.timeoutSec + 300)
) recipeNames;
assert jobIsExact ci.templates.guestprobe 120;
# M13: the probe sibling is the job template except for the probe switch.
assert builtins.all (
  name:
  withoutEnvironment services.${ci.templates.probe name}
  == withoutEnvironment services.${ci.templates.job name}
  && services.${ci.templates.probe name}.serviceConfig.Environment == [ "HELIX_CI_PROBE=1" ]
  && services.${ci.templates.job name}.serviceConfig.Environment == [ ]
) recipeNames;
assert builtins.all (
  name: expected.${ci.templates.probe name} == expected.${ci.templates.job name}
) recipeNames;
# H7, L6: raw disks only, backing files off, a reset ends the VMM, no
# network, vsock, shared filesystem, API socket or other device.
assert count "path=" vmmSource == 3;
assert count "image_type=raw" vmmSource == 3;
assert count "backing_files=off" vmmSource == 3;
assert lib.hasInfix "--guest-reset-action exit-vmm" vmmSource;
assert lib.hasInfix "nested=off" vmmSource;
assert lib.hasInfix "--seccomp true" vmmSource;
assert builtins.all (flag: !lib.hasInfix flag vmmSource) [
  "--api-socket"
  "--net"
  "--vsock"
  "--fs"
  "--pmem"
  "--device"
  "--vdpa"
  "--user-device"
  "--generic-vhost-user"
  "vhost_user"
  "socket="
  "--restore"
];
# H5: no credential on any command line.
assert builtins.all (
  line:
  !(
    lib.hasInfix "Authorization" line
    || lib.hasInfix "extraHeader" line
    || lib.hasInfix "extraheader" line
  )
) execStarts;
assert !(lib.any (unit: unit.serviceConfig ? LoadCredential) (builtins.attrValues ciUnits));
# H2: every CI unit has its own ceilings; /tmp is never on the root disk.
assert builtins.all (
  unit:
  let
    sc = unit.serviceConfig;
  in
  sc ? MemoryMax
  && sc.MemorySwapMax == "0"
  && sc ? TasksMax
  # A runtime ceiling that systemd honours: RuntimeMaxSec= for a running
  # service, TimeoutStartSec= for a oneshot (which ignores RuntimeMaxSec=).
  && (
    if sc.Type == "oneshot" then sc ? TimeoutStartSec && !(sc ? RuntimeMaxSec) else sc ? RuntimeMaxSec
  )
  && sc.LimitCORE == 0
  && sc ? LimitFSIZE
  && sc.PrivateNetwork
  && sc.PrivateTmp == "disconnected"
  && sc.ProtectProc == "invisible"
  && sc.CapabilityBoundingSet == ""
  && sc.NoNewPrivileges
) (builtins.attrValues ciUnits);
assert services."helix-ci-fetch@".serviceConfig.MemoryMax == "1G";
assert services."helix-ci-fetch@".serviceConfig.User == "helix-ci-fetch";
assert services."helix-ci-fetch@".serviceConfig.ReadWritePaths == [ "${scratch}/%i/spool" ];
assert services."helix-ci-dispatch@".serviceConfig.MemoryMax == "512M";
assert services."helix-ci-dispatch@".serviceConfig.User == "helix-ci";
assert services."helix-ci-dispatch@".serviceConfig.ReadWritePaths == [ "${scratch}/%i" ];
# State lives only on the platform's image; no tmpfiles line races its mount.
assert !builtins.any (lib.hasInfix "/var/lib/helix-ci") enabled.systemd.tmpfiles.rules;
# The dispatcher may start and stop only the job-template instances it names.
assert lib.hasInfix ''subject.user == "helix-ci"'' enabled.security.polkit.extraConfig;
assert lib.hasInfix ''/^helix-ci-job-[a-z0-9-]+@[0-9a-f]{32}\.service$/''
  enabled.security.polkit.extraConfig;
assert lib.hasInfix ''(verb == "start" || verb == "stop")'' enabled.security.polkit.extraConfig;
# The only other grant: reset-failed on one job's admission unit. Structural,
# not substrings (review of #260): exactly one rule for the helix-ci user,
# with exactly two grants and three verb tests.
assert
  let
    parts = lib.splitString ''subject.user == "helix-ci"'' enabled.security.polkit.extraConfig;
    rule = builtins.head (lib.splitString "});" (builtins.elemAt parts 1));
    count = needle: builtins.length (lib.splitString needle rule) - 1;
  in
  builtins.length parts == 2
  && count "polkit.Result.YES" == 2
  && count "verb ==" == 3
  && count ''verb == "start"'' == 1
  && count ''verb == "stop"'' == 1
  && count ''verb == "reset-failed"'' == 1
  && lib.hasInfix ''/^helix-ci-admit@helix-ci-job-[a-z0-9-]+:[0-9a-f]{32}\.service$/'' rule;
# M5: the run-time check expects exactly the declared values, including the
# sandbox's shape (system calls, namespaces, binds, hidden paths, ExecStart).
assert builtins.all (
  template:
  let
    rules = expected.${template};
  in
  rules.MemoryMax.value == toString (4608 * 1024 * 1024)
  && rules.MemorySwapMax.value == "0"
  && rules.TasksMax.value == "64"
  && rules.OOMPolicy.value == "continue"
  && rules.CPUQuotaPerSecUSec.value == 4000000
  && rules.AllowedCPUs.value == "4-7 12-15"
  && rules.DevicePolicy.value == "closed"
  && rules.DeviceAllow.value == "/dev/kvm rw"
  && rules.PrivateNetwork.value == "yes"
  && rules.BindLogSockets.value == "no"
  && rules.PrivateTmp.value == "yes"
  && rules.PrivateTmpEx.value == "disconnected"
  && rules.ProtectProc.value == "invisible"
  && rules.RestrictNamespaces.value == "yes"
  && rules.SystemCallFilter.kind == "syscall-allowlist"
  && builtins.elem "mount" rules.SystemCallFilter.value
  &&
    rules.BindPaths.value == [
      "/dev/kvm"
      "${scratch}/%i/job/result.raw"
      "${scratch}/%i/job/serial.log"
      "${scratch}/%i/job/console.log"
    ]
  &&
    rules.BindReadOnlyPaths.value == [
      "${scratch}/%i/job/input.raw"
      "${scratch}/%i/job/args"
    ]
  && builtins.elem "/run/user" rules.InaccessiblePaths.value
  && lib.hasInfix "helix-ci-vmm-" rules.ExecStart.value
  && rules.LimitCORE.value == "0"
  && rules.Slice.value == "helix-ci-job.slice"
) (builtins.attrNames expected);
assert lib.sort lib.lessThan (builtins.attrNames expected) == lib.sort lib.lessThan vmmTemplates;
assert builtins.all (
  name: expected.${ci.templates.job name}.RuntimeMaxUSec.value == ci.runtimeSeconds.${name} * 1000000
) recipeNames;
# M1: the posture probe covers what the checklist names, and the limits it
# reads from its own cgroup are the declared ones.
assert builtins.all (path: builtins.elem path posture.denied_paths) (
  [
    "/home"
    "/run/user"
    "/etc/helix-ci"
    "/etc/nixos/secrets"
    "/var/lib"
    "/var/lib/helix-ci"
    "/run/helix-resources/lease"
    "/dev/dri"
    "/dev/vhost-net"
    "/dev/vhost-vsock"
  ]
  ++ builtins.filter (lib.hasPrefix "/mnt/") (builtins.attrNames config.fileSystems)
);
assert builtins.all (path: builtins.elem path posture.denied_sockets) [
  "/run/dbus/system_bus_socket"
  "/run/systemd/journal/socket"
  "/run/systemd/userdb/io.systemd.DynamicUser"
];
assert builtins.elem [ "127.0.0.1" 11434 ] posture.denied_tcp;
assert builtins.any (target: builtins.head target == infernalnexus.host) posture.denied_tcp;
assert
  posture.rw_paths == [
    "/dev/kvm"
    "/job/result.raw"
    "/job/serial.log"
    "/job/console.log"
  ];
assert posture.group == enabled.users.groups.kvm.gid;
assert
  posture.cgroup == {
    slice = "helix-ci-job.slice";
    "memory.max" = toString (4608 * 1024 * 1024);
    "memory.swap.max" = "0";
    "pids.max" = "64";
    "cpu.max" = "400000 100000";
    "cpuset.cpus.effective" = "4-7,12-15";
  };
assert posture.exceed_memory_bytes > 4608 * 1024 * 1024;
assert posture.exceed_tasks > 64;
true
