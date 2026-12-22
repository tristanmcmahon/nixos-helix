context:
let
  inherit (context) config lib;
  helix = import ../../config/helix.nix;
  devices = [
    "kvm"
    "vhost-net"
    "vhost-vsock"
  ];
  modprobe = config.environment.etc."modprobe.d/nixos.conf".text;
  modprobeLines = map lib.trim (lib.splitString "\n" modprobe);
  rules = builtins.filter (line: line != "") (lib.splitString "\n" config.services.udev.extraRules);
  # Every local rule that could set these nodes' mode or group: one naming
  # them, a glob on kvm or vhost, or a misc-subsystem rule, that assigns MODE
  # or GROUP.
  touchesNodes =
    line:
    (
      builtins.match ''.*KERNEL=="(kvm|vhost)[^"]*".*'' line != null
      || lib.hasInfix ''SUBSYSTEM=="misc"'' line
    )
    && (lib.hasInfix "MODE" line || lib.hasInfix "GROUP" line);
  nodeRules = builtins.filter touchesNodes rules;
  kvmMembers = lib.sort lib.lessThan (
    builtins.attrNames (
      lib.filterAttrs (_: user: builtins.elem "kvm" user.extraGroups) config.users.users
    )
  );
  tmpfilesForNodes = builtins.filter (
    line: builtins.any (device: builtins.match "[^ ]+ +/dev/${device}( .*|$)" line != null) devices
  ) config.systemd.tmpfiles.rules;
  settingsForNodes = lib.concatMap (
    group:
    builtins.filter (path: lib.hasPrefix "/dev/kvm" path || lib.hasPrefix "/dev/vhost" path) (
      builtins.attrNames group
    )
  ) (builtins.attrValues config.systemd.tmpfiles.settings);
in
# Increment 0 of Operation Captive Power (owner decision D2): no nested SVM,
# KVM and vhost devices 0660 root:kvm, host virtualisation kept through the
# kvm group (owner) and a nixbld ACL on /dev/kvm (Nix VM tests). The built
# rule directories, packages included, are replayed by
# tests/kvm-device-policy.nix in check.sh --full.
assert builtins.elem "options kvm_amd nested=0" modprobeLines;
assert
  builtins.filter (line: lib.hasInfix "nested" line) modprobeLines == [
    "options kvm_amd nested=0"
  ];
assert
  !builtins.any (
    parameter: lib.hasInfix "nested" parameter || lib.hasPrefix "kvm" parameter
  ) config.boot.kernelParams;
# kvm_amd loads once, in stage 2 (hardware-configuration.nix); keeping it out
# of the initrd keeps a single load path whose module options this file pins.
assert !builtins.elem "kvm-amd" config.boot.initrd.kernelModules;
assert !builtins.elem "kvm_amd" config.boot.initrd.kernelModules;
assert !builtins.elem "kvm-amd" config.boot.initrd.availableKernelModules;
assert !builtins.elem "kvm_amd" config.boot.initrd.availableKernelModules;
# Exactly one local rule per node, each 0660 root:kvm, and no other local rule
# (a kvm or vhost glob, or the misc subsystem) that could loosen them.
assert builtins.length nodeRules == 3;
assert builtins.all (
  device:
  builtins.length (
    builtins.filter (
      line:
      lib.hasPrefix ''KERNEL=="${device}", GROUP="kvm", MODE="0660", OPTIONS+="static_node=${device}"'' line
    ) nodeRules
  ) == 1
) devices;
assert builtins.all (line: builtins.match ''.*MODE:?="([0-7]+)".*'' line == [ "0660" ]) nodeRules;
assert !builtins.any (line: lib.hasInfix "0666" line) rules;
# The nixbld ACL: udev sets it on the kvm rule itself, tmpfiles restores it.
assert builtins.any (
  line:
  lib.hasPrefix ''KERNEL=="kvm",'' line
  && lib.hasSuffix ''/bin/setfacl -m group:nixbld:rw /dev/kvm"'' line
) nodeRules;
# tmpfiles: systemd's static-nodes-permissions.conf (which sets 0666 with `z`
# adjust lines, all of which apply in file order) is shadowed by name, and
# the only other line for these nodes is the ACL. The effective result is
# proved by running systemd-tmpfiles in tests/kvm-device-policy.nix.
assert tmpfilesForNodes == [ "a+ /dev/kvm - - - - group:nixbld:rw" ];
assert config.environment.etc."tmpfiles.d/static-nodes-permissions.conf".enable;
assert lib.hasInfix "static-nodes-permissions.conf" (
  toString config.environment.etc."tmpfiles.d/static-nodes-permissions.conf".source
);
assert settingsForNodes == [ ];
# Ordinary host virtualisation: the owner is the only kvm member. Nix build
# users get /dev/kvm through the ACL, since the build sandbox drops
# supplementary groups.
assert config.users.groups.kvm.gid == 302;
assert config.nix.nrBuildUsers > 0;
assert kvmMembers == [ helix.user ];
assert lib.sort lib.lessThan config.users.groups.kvm.members == kvmMembers;
assert config.users.groups.nixbld.gid == 30000;
assert builtins.elem "kvm" config.nix.settings.system-features;
true
