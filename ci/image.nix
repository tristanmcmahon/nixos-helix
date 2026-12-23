# Build the Helix CI guest image (Operation Captive Power, increment 1).
#
#   nix-build ci/image.nix          -> result/{vmlinux,initrd,root.erofs,cmdline,recipes.json,audit.txt}
#   nix-build ci/image.nix --argstr variant probe
#                                   -> the guest-root probe variant (ci/probe-guest.nix),
#                                      booted only by the activation checklist
#
# Build only: nothing here boots a VM, installs a unit or touches GitHub. The
# image derivation depends on the closure audit (ci/audit.py), so an image
# containing a secret-shaped file, an owner path, network configuration or a
# setuid/setgid file cannot be built at all.
#
# Disk contract for the launcher (increment 2): vda = root.erofs, vdb = the
# framed input bundle, vdc = the result device, each passed to Cloud
# Hypervisor with an explicit raw image type; the kernel command line is
# `cmdline` plus helix_ci.recipe=, helix_ci.nonce=, helix_ci.sha= and
# helix_ci.tree=. The console (hvc0) carries boot and step output; the serial
# port (ttyS0) carries only the supervisor's HELIX-CI-* markers.
{
  variant ? "job",
}:
assert builtins.elem variant [
  "job"
  "probe"
];
let
  nixpkgsPath = import ../nixpkgs.nix;
  probe = variant == "probe";
  guest = import (nixpkgsPath + "/nixos/lib/eval-config.nix") {
    system = null;
    modules = [ (if probe then ./probe-guest.nix else ./guest.nix) ];
  };
  inherit (guest) config pkgs;
  toplevel = config.system.build.toplevel;
  kernel = config.boot.kernelPackages.kernel;
  closure = pkgs.closureInfo { rootPaths = [ toplevel ]; };
  cmdline = "init=${toplevel}/init ${toString config.boot.kernelParams}";
  # The closure as an lz4hc-compressed erofs, packed as nixos/lib/erofs-store-image.nix
  # does (fixed uid, gid, UUID and timestamps, so the image is reproducible).
  root =
    pkgs.runCommand "helix-ci-root.erofs"
      {
        nativeBuildInputs = [
          pkgs.gnutar
          pkgs.erofs-utils
        ];
      }
      ''
        tar --create --absolute-names --verbatim-files-from \
          --transform 'flags=rSh;s|/nix/store/||' \
          --files-from ${closure}/store-paths \
          | mkfs.erofs --quiet -zlz4hc --force-uid=0 --force-gid=0 -L helix-ci-store \
              -U 6c1e6a1f-4d1b-4f43-9a0e-7f3c5e2b9d10 -T 0 --hard-dereference --tar=f "$out"
      '';
  # Cloud Hypervisor boots the ELF vmlinux through PVH; the debug sections
  # (about 330 MiB) are dropped, the PVH note and the code are kept.
  vmlinux = pkgs.runCommand "helix-ci-vmlinux" { nativeBuildInputs = [ pkgs.binutils ]; } ''
    strip --strip-debug -o "$out" ${kernel.dev}/vmlinux
  '';
  audit =
    pkgs.runCommand "helix-ci-image-audit"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.zstd
        ];
        # The audit reads the guest closure; it must not become part of it.
        allowSubstitutes = false;
        # Only the probe variant may carry the msr driver (to try EFER.SVME).
        HELIX_CI_AUDIT_EXTRA_MODULES = if probe then "msr" else "";
      }
      ''
        zstd -dc < ${toplevel}/initrd > initrd.cpio
        python3 -I ${./audit.py} ${closure}/store-paths ${toplevel} initrd.cpio > "$out"
      '';
  image = pkgs.runCommand (if probe then "helix-ci-probe-image" else "helix-ci-image") { } ''
    mkdir -p "$out"
    ln -s ${vmlinux} "$out/vmlinux"
    ln -s ${toplevel}/initrd "$out/initrd"
    ln -s ${root} "$out/root.erofs"
    ln -s ${config.helix.ciGuest.recipesJson} "$out/recipes.json"
    ln -s ${toplevel} "$out/toplevel"
    cp ${audit} "$out/audit.txt"
    printf '%s\n' ${pkgs.lib.escapeShellArg cmdline} > "$out/cmdline"
    printf '%s\n' ${toString config.helix.ciGuest.uid} > "$out/ci-uid"
  '';
in
image
// {
  inherit
    audit
    closure
    config
    root
    toplevel
    ;
}
