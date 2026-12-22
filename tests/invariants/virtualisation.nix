context:
let
  inherit (context) config lib;
  devices = [
    "kvm"
    "vhost-net"
    "vhost-vsock"
  ];
  modprobe = config.environment.etc."modprobe.d/nixos.conf".text;
  modprobeLines = map lib.trim (lib.splitString "\n" modprobe);
  rules = lib.splitString "\n" config.services.udev.extraRules;
  expectedRule =
    device: ''KERNEL=="${device}", GROUP="kvm", MODE="0660", OPTIONS+="static_node=${device}"'';
  # Every local rule line that names one of the three devices.
  deviceRules = builtins.filter (
    line: builtins.any (device: lib.hasInfix ''KERNEL=="${device}"'' line) devices
  ) rules;
  buildUsers = map (n: "nixbld${toString n}") (lib.range 1 config.nix.nrBuildUsers);
  kvmMembers = lib.sort lib.lessThan (
    builtins.attrNames (
      lib.filterAttrs (_: user: builtins.elem "kvm" user.extraGroups) config.users.users
    )
  );
in
# Increment 0 of Operation Captive Power (owner decision D2): no nested SVM,
# KVM and vhost devices 0660 root:kvm, host virtualisation kept through the
# kvm group. A guest that reaches ring 0 must not be able to enable SVM.
assert builtins.elem "options kvm_amd nested=0" modprobeLines;
assert
  builtins.filter (line: lib.hasInfix "nested" line) modprobeLines == [
    "options kvm_amd nested=0"
  ];
assert
  !builtins.any (
    parameter: lib.hasInfix "nested" parameter || lib.hasPrefix "kvm" parameter
  ) config.boot.kernelParams;
# kvm_amd loads in stage 2, where /etc/modprobe.d applies; loading it from the
# initrd would bypass the option.
assert !builtins.elem "kvm-amd" config.boot.initrd.kernelModules;
assert !builtins.elem "kvm_amd" config.boot.initrd.kernelModules;
assert !builtins.elem "kvm-amd" config.boot.initrd.availableKernelModules;
assert !builtins.elem "kvm_amd" config.boot.initrd.availableKernelModules;
# Exactly one rule per device, each 0660 root:kvm; nothing local reopens them.
assert deviceRules == map expectedRule devices;
assert !builtins.any (line: lib.hasInfix "0666" line) rules;
# Ordinary host virtualisation: the owner and the Nix build users (the
# daemon's `kvm` system feature, used by nixos-test builds) are the only
# members. Any new member is a deliberate change to this list.
assert config.users.groups.kvm.gid == 302;
assert config.nix.nrBuildUsers > 0;
assert
  kvmMembers == lib.sort lib.lessThan (
    [
      "tristan"
    ]
    ++ buildUsers
  );
assert lib.sort lib.lessThan config.users.groups.kvm.members == kvmMembers;
true
