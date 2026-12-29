{
  config,
  lib,
  pkgs,
  ...
}:

# Host virtualisation hardening (Operation Captive Power, increment 0; owner
# decision D2, 2026-12-23). Helix CI will run candidate code in KVM guests, so
# the host's virtualisation surface is narrowed before any guest exists:
#
# - Nested SVM is off. With `nested=1` a guest that reaches its own ring 0 can
#   set EFER.SVME and run VMRUN, which the host kernel's nested-SVM code then
#   emulates; that code has had guest-to-host escapes (CVE-2021-29657,
#   CVE-2021-3653, CVE-2021-3656). Nothing on Helix uses nested
#   virtualisation. The option is read when kvm_amd loads, so it takes effect
#   after a reboot.
# - /dev/kvm, /dev/vhost-net and /dev/vhost-vsock become 0660 root:kvm. The
#   NixOS systemd build makes all three 0666, so every local uid (every
#   service, DynamicUser and sandboxed tool) can create VMs and vhost workers.
#   Two places set the mode, and both are overridden:
#   - the udev rules here land in 99-local.rules, after systemd's
#     50-udev-default.rules, and a later MODE= wins;
#   - systemd's tmpfiles static-nodes-permissions.conf also says 0666 with
#     `z` lines. `z` is an adjust item: every file's lines run, in file
#     order, so an earlier 0660 line would simply be overwritten. The file is
#     shadowed by name instead (/etc/tmpfiles.d replaces a packaged file of
#     the same name): upstream's text with only these three lines changed,
#     and the build fails if upstream stops carrying them as expected.
#
# Ordinary host virtualisation is preserved without a world-writable node. The
# audit before this change (docs/helix-ci.md) found no current consumer.
# - The owner joins the kvm group, for local VMs.
# - Nix builds with the daemon's `kvm` system feature (nixos-test VM tests)
#   run in a user namespace that drops supplementary groups (setgroups is
#   denied; observed on Helix), so kvm membership would not reach them and
#   QEMU would silently fall back to TCG. The sandbox keeps the build user's
#   primary group, nixbld, so /dev/kvm carries the POSIX ACL entry
#   group:nixbld:rw. udev sets it whenever it handles the device and tmpfiles
#   restores it. scripts/kvm-access-check.sh proves it after deployment.
# - Helix CI job units get the kvm group through SupplementaryGroups=kvm.
let
  helix = import ../config/helix.nix;
  devices = [
    "kvm"
    "vhost-net"
    "vhost-vsock"
  ];
  nixbldAcl = "${pkgs.acl}/bin/setfacl -m group:nixbld:rw /dev/kvm";
  # systemd's own static-nodes-permissions.conf with the three nodes at
  # 0660 root:kvm; every other line verbatim.
  staticNodesPermissions =
    pkgs.runCommand "static-nodes-permissions.conf" { nativeBuildInputs = [ pkgs.gnused ]; }
      ''
        upstream=${config.systemd.package}/example/tmpfiles.d/static-nodes-permissions.conf
        sed -E 's#^z (/dev/(kvm|vhost-net|vhost-vsock)) +0666 +- +kvm +-$#z \1 0660 root kvm -#' "$upstream" > "$out"
        for device in kvm vhost-net vhost-vsock; do
          grep -qxE "z /dev/$device 0660 root kvm -" "$out" || {
            echo "upstream static-nodes-permissions.conf no longer sets /dev/$device as expected" >&2
            exit 1
          }
        done
        if grep -E '^[^#]*/dev/(kvm|vhost-net|vhost-vsock)' "$out" | grep -qv ' 0660 root kvm -$'; then
          echo "a line for a KVM or vhost node is still not 0660 root:kvm" >&2
          exit 1
        fi
        test "$(grep -cvE '/dev/(kvm|vhost-net|vhost-vsock)' "$out")" = "$(grep -cvE '/dev/(kvm|vhost-net|vhost-vsock)' "$upstream")"
      '';
  rule =
    device:
    ''KERNEL=="${device}", GROUP="kvm", MODE="0660", OPTIONS+="static_node=${device}"''
    + lib.optionalString (device == "kvm") '', RUN+="${nixbldAcl}"'';
in
{
  boot.extraModprobeConfig = ''
    options kvm_amd nested=0
  '';

  services.udev.extraRules = lib.concatMapStrings (device: rule device + "\n") devices;

  environment.etc."tmpfiles.d/static-nodes-permissions.conf".source = staticNodesPermissions;

  systemd.tmpfiles.rules = [ "a+ /dev/kvm - - - - group:nixbld:rw" ];

  users.users.${helix.user}.extraGroups = [ "kvm" ];

  # The ACL names the build users' primary group; it must exist with them.
  assertions = [
    {
      assertion = config.nix.enable && config.nix.nrBuildUsers > 0;
      message = "system/virtualisation.nix grants /dev/kvm to the nixbld group; Nix build users must exist.";
    }
  ];
}
