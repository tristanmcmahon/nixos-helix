{ config, lib, ... }:

# Host virtualisation hardening (Operation Captive Power, increment 0; owner
# decision D2, 2026-12-23). Helix CI will run candidate code in KVM guests, so
# the host's virtualisation surface is narrowed before any guest exists:
#
# - Nested SVM is off. With `nested=1` a guest that reaches its own ring 0 can
#   set EFER.SVME and run VMRUN, which the host kernel's nested-SVM code then
#   emulates; that code has had guest-to-host escapes (CVE-2021-29657,
#   CVE-2021-3653, CVE-2021-3656). Nothing on Helix uses nested
#   virtualisation. The option is read when kvm_amd loads (stage 2, from
#   hardware-configuration.nix's boot.kernelModules), so it takes effect after
#   a reboot.
# - /dev/kvm, /dev/vhost-net and /dev/vhost-vsock become 0660 root:kvm. The
#   NixOS systemd build makes all three 0666, so every local uid (every
#   service, DynamicUser and sandboxed tool) can create VMs and vhost workers.
#   These rules land in 99-local.rules and override the MODE of systemd's
#   50-udev-default.rules; static_node keeps the boot-time node permissions in
#   step with them.
#
# Ordinary host virtualisation is preserved by group membership rather than a
# world-writable node. The audit before this change (docs/helix-ci.md) found
# no current consumer; the owner and the Nix build users are added so that
# local VMs and nixos-test builds (the daemon's `kvm` system feature) keep
# working. Nix sets a build user's supplementary groups inside its sandbox.
# Helix CI job units get the group through SupplementaryGroups=kvm.
let
  owner = "tristan";
  devices = [
    "kvm"
    "vhost-net"
    "vhost-vsock"
  ];
  rule = device: ''KERNEL=="${device}", GROUP="kvm", MODE="0660", OPTIONS+="static_node=${device}"'';
  buildUsers = map (n: "nixbld${toString n}") (lib.range 1 config.nix.nrBuildUsers);
in
{
  boot.extraModprobeConfig = ''
    options kvm_amd nested=0
  '';

  services.udev.extraRules = lib.concatMapStrings (device: rule device + "\n") devices;

  users.users = lib.genAttrs ([ owner ] ++ buildUsers) (_: {
    extraGroups = [ "kvm" ];
  });
}
