# Helix CI guest-root probe image (Operation Captive Power, increment 2).
#
# The job guest (ci/guest.nix) with one difference: the supervisor unit runs
# ci/svm-probe.py instead of a recipe, and the msr driver is present so the
# probe can try to set EFER.SVME as guest root. It never receives candidate
# input and is booted only by the helix-ci-guestprobe@ template, for the
# increment 2 activation checklist (items 2 and 3). It is a separate image:
# the job image's module allow-list does not change.
{ lib, pkgs, ... }:
{
  imports = [ ./guest.nix ];

  boot.initrd.kernelModules = [ "msr" ];

  systemd.services.helix-ci-supervisor = {
    description = lib.mkForce "Helix CI guest-root probe: report, then reset";
    serviceConfig.ExecStart = lib.mkForce (
      lib.escapeShellArgs [
        "${pkgs.python312}/bin/python3"
        "-I"
        "-B"
        "${./svm-probe.py}"
        "${./supervisor.py}"
        "/dev/vdc"
        "/dev/ttyS0"
      ]
    );
  };
}
