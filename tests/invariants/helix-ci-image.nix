# Helix CI guest image (Operation Captive Power, increment 1): evaluation-time
# invariants. The build-time closure audit (ci/audit.py) is a dependency of
# the image itself; these assertions cover what the module system decides.
context:
let
  inherit (context) lib;
  image = import ../../ci/image.nix;
  guest = image.config;
  inherit (guest.helix.ciGuest) uid recipes;
  isOid = value: builtins.isString value && builtins.match "[0-9a-f]{40}" value != null;
  normalUsers = lib.filterAttrs (_: user: user.isNormalUser) guest.users.users;
  supervisor = guest.systemd.services.helix-ci-supervisor;
  recipeIsComplete =
    recipe:
    let
      names = map (step: step.name) recipe.steps;
    in
    builtins.isInt recipe.timeoutSec
    && recipe.timeoutSec > 0
    && builtins.isInt recipe.cpuFloorUsec
    && recipe.cpuFloorUsec > 0
    && builtins.isInt recipe.minTests
    && recipe.minTests > 0
    && builtins.isBool recipe.userNamespaces
    && recipe.reviewedWorkflowsTrees != [ ]
    && builtins.all isOid recipe.reviewedWorkflowsTrees
    && builtins.all isOid (builtins.attrValues recipe.reviewedRunnerBlobs)
    && builtins.all builtins.isString recipe.mustBeAbsent
    && builtins.elem "conftest.py" recipe.mustBeAbsent
    && builtins.elem "sitecustomize.py" recipe.mustBeAbsent
    && recipe.stdlibShadowFree != [ ]
    && recipe.steps != [ ]
    && lib.unique names == names
    && builtins.all (
      step:
      step.timeoutSec > 0
      && step.timeoutSec <= recipe.timeoutSec
      && builtins.elem step.count [
        null
        "stdout"
        "channel"
      ]
      && step.argv != [ ]
    ) recipe.steps
    # Some step must report a count, or the floor could never be met honestly.
    && builtins.any (step: step.count != null) recipe.steps;
in
# The recipe registry is exactly hamLife and hamLights, with pinned ids.
assert
  builtins.attrNames recipes == [
    "hamlife-suite"
    "hamlights-unit"
  ];
assert recipes.hamlife-suite.repo == "tristanmcmahon/hamLife";
assert recipes.hamlife-suite.repoId == 1495388375;
assert recipes.hamlights-unit.repo == "tristanmcmahon/hamLights";
assert recipes.hamlights-unit.repoId == 1495421279;
assert builtins.all recipeIsComplete (builtins.attrValues recipes);
# B3: the runner is the image's own; what it imports from the checkout at
# start-up is pinned, absent or refused when it shadows the stdlib (H-B).
assert isOid recipes.hamlife-suite.reviewedRunnerBlobs."tests/__init__.py";
assert builtins.elem "tests/__init__.py" recipes.hamlights-unit.mustBeAbsent;
assert builtins.elem "." recipes.hamlife-suite.stdlibShadowFree;
assert builtins.elem "tests" recipes.hamlights-unit.stdlibShadowFree;
assert builtins.all (
  recipe:
  builtins.all (
    step:
    step.count == null
    || (step.count == "channel" && builtins.elem "${../../ci/test-runner.py}" step.argv)
  ) recipe.steps
) (builtins.attrValues recipes);
# M3: user namespaces only where a recipe's own tests need them.
assert !recipes.hamlights-unit.userNamespaces;
# No networking: no interfaces, DHCP, wireless, network daemons or remote login.
assert guest.networking.interfaces == { };
assert !guest.networking.useDHCP;
assert !guest.networking.dhcpcd.enable;
assert !guest.networking.useNetworkd;
assert !guest.networking.networkmanager.enable;
assert !guest.networking.wireless.enable;
assert !guest.services.openssh.enable;
assert !guest.services.resolved.enable;
assert guest.systemd.network.networks == { };
assert !(builtins.any (lib.hasPrefix "ip=") guest.boot.kernelParams);
assert builtins.all (regex: builtins.elem regex guest.system.forbiddenDependenciesRegexes) [
  "-sudo-"
  "-dhcpcd-"
  "-networkmanager-"
  "perl"
];
# No setuid or setgid binaries, and nothing that grants privilege.
assert !guest.security.enableWrappers;
assert guest.security.wrappers == { };
assert !guest.security.sudo.enable;
assert !guest.security.sudo-rs.enable;
assert !guest.security.polkit.enable;
# The unprivileged test user: fixed uid, no groups, no password, no login.
assert guest.users.users.ci.uid == uid;
assert guest.users.groups.ci.gid == uid;
assert guest.users.users.ci.extraGroups == [ ];
assert guest.users.users.ci.hashedPassword == "!";
assert guest.users.users.root.hashedPassword == "!";
assert normalUsers == { };
assert !guest.users.mutableUsers;
assert builtins.elem "systemd.getty_auto=0" guest.boot.kernelParams;
assert !guest.systemd.enableEmergencyMode;
# An appliance with a read-only store and no owner configuration inside it.
assert !guest.nix.enable;
assert !guest.system.copySystemConfiguration;
assert guest.fileSystems."/".fsType == "tmpfs";
assert guest.fileSystems."/nix/store".fsType == "erofs";
assert builtins.elem "ro" guest.fileSystems."/nix/store".options;
assert
  !(builtins.any (
    fs:
    builtins.elem fs.fsType [
      "nfs"
      "cifs"
      "virtiofs"
      "9p"
    ]
  ) (builtins.attrValues guest.fileSystems));
# The supervisor: guest root, a delegated cgroup, and power-off either way.
assert supervisor.serviceConfig.User == "root";
assert supervisor.serviceConfig.Delegate;
assert supervisor.serviceConfig.OOMScoreAdjust == -1000;
assert lib.hasInfix "/dev/ttyS0" supervisor.serviceConfig.ExecStart;
assert !(builtins.any (lib.hasPrefix "console=ttyS0") guest.boot.kernelParams);
assert supervisor.unitConfig.SuccessAction == "poweroff-force";
assert supervisor.unitConfig.FailureAction == "poweroff-force";
assert lib.hasInfix "/dev/vdb" supervisor.serviceConfig.ExecStart;
assert lib.hasInfix "/dev/vdc" supervisor.serviceConfig.ExecStart;
assert guest.boot.kernel.sysctl."kernel.io_uring_disabled" == 2;
assert guest.boot.kernel.sysctl."kernel.unprivileged_bpf_disabled" == 1;
# The guest is never part of the Helix system itself.
assert !(builtins.hasAttr "helix-ci-supervisor" context.config.systemd.services);
true
