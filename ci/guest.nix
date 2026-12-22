# Helix CI guest: a small NixOS system that boots inside a disposable Cloud
# Hypervisor microVM (Operation Captive Power, increment 1: build only).
#
# Devices the host launcher (increment 2) attaches, in this order, every one
# with an explicit raw image type (review H7):
#   vda  this image's Nix store (erofs, read-only)       -> /nix/store
#   vdb  the framed git bundle of the commit (raw, ro)   -> cloned and verified
#   vdc  the fixed-size result device (raw)              <- result record
# plus a virtio console (hvc0: boot and step output) and a serial port
# (ttyS0: trusted markers only, written by the supervisor and never echoed to
# by steps). There is no network device, configuration or daemon.
# The supervisor contract is in ci/supervisor.py and docs/helix-ci.md.
#
# The guest is evaluated on its own by ci/image.nix; it is not imported by
# configuration.nix and changes nothing on Helix.
{
  config,
  lib,
  pkgs,
  modulesPath,
  ...
}:
let
  registry = import ./recipes.nix { inherit pkgs; };
  recipesJson = pkgs.writeText "helix-ci-recipes.json" (builtins.toJSON registry.recipes);
  ciUid = 1000;
  guestModules = [
    "virtio_pci"
    "virtio_blk"
    "virtio_console"
    "erofs"
    # Needed by the perlless /etc (system.etc.overlay mounts an erofs /etc
    # metadata image with overlayfs); the supervisor itself does not use it.
    "overlay"
  ];
  fullModules = lib.getOutput "modules" config.boot.kernelPackages.kernel;
  # Only the modules the guest needs (and the initrd's own set, which is built
  # from this tree), with the metadata files the initrd builder expects back.
  guestModuleTree =
    let
      shrunk = pkgs.makeModulesClosure {
        kernel = fullModules;
        firmware = pkgs.emptyDirectory;
        rootModules = lib.unique (
          guestModules ++ config.boot.initrd.availableKernelModules ++ config.boot.initrd.kernelModules
        );
      };
    in
    pkgs.runCommand "helix-ci-guest-modules" { } ''
      cp -r --no-preserve=mode ${shrunk} "$out"
      version=$(ls "$out/lib/modules")
      for name in modules.order modules.builtin modules.builtin.modinfo; do
        cp ${fullModules}/lib/modules/"$version"/"$name" "$out/lib/modules/$version/"
      done
    '';
in
{
  imports = [
    (modulesPath + "/profiles/minimal.nix")
    (modulesPath + "/profiles/perlless.nix")
  ];

  options.helix.ciGuest = {
    uid = lib.mkOption {
      type = lib.types.int;
      readOnly = true;
      default = ciUid;
      description = "uid and gid of `ci`; the host builds input trees owned by it.";
    };
    recipes = lib.mkOption {
      type = lib.types.attrs;
      readOnly = true;
      default = registry.recipes;
      description = "The rendered recipe registry (what recipes.json holds).";
    };
    recipesJson = lib.mkOption {
      type = lib.types.package;
      readOnly = true;
      default = recipesJson;
      description = "The rendered recipe registry baked into the image.";
    };
  };

  config = {
    system = {
      inherit ((import ../release.nix)) stateVersion;
      # An appliance: no rebuild and no installer tools.
      switch.enable = false;
      disableInstallerTools = true;
      # Only the modules the guest needs (see guestModuleTree).
      modulesTree = lib.mkForce [ guestModuleTree ];
      nssModules = lib.mkForce [ ];
      # Closure-level guards, enforced by the NixOS top-level build itself.
      forbiddenDependenciesRegexes = [
        "-sudo-"
        "-dhcpcd-"
        "-networkmanager-"
        "-wpa_supplicant-"
        "-iwd-"
        "-polkit-"
      ];
    };
    nixpkgs.hostPlatform = "x86_64-linux";
    nix.enable = false;
    programs.nano.enable = false;

    # Stock kernel from the pinned nixpkgs (cached; never compiled here). The
    # virtio and filesystem drivers it needs are loaded in the initrd, and the
    # running system carries only those modules (not the whole 138 MiB tree).
    boot = {
      loader.grub.enable = false;
      enableContainers = false;
      initrd.includeDefaultModules = false;
      initrd.kernelModules = guestModules;
      kernelParams = [
        "console=hvc0"
        "quiet"
        # A panic reboots at once rather than hanging until the host timeout
        # (which would be charged as timed_out); the reboot then finds the
        # in-progress marker on vdc and refuses to run again (review H-C).
        "panic=-1"
        "systemd.getty_auto=0"
        "systemd.show_status=error"
      ];
      kernel.sysctl = {
        "kernel.dmesg_restrict" = 1;
        "kernel.kptr_restrict" = 2;
        "kernel.unprivileged_bpf_disabled" = 1;
        "kernel.panic_on_oops" = 1;
        "kernel.io_uring_disabled" = 2;
        "kernel.perf_event_paranoid" = 3;
        "kernel.yama.ptrace_scope" = 2;
      };
    };

    fileSystems = {
      "/" = {
        device = "tmpfs";
        fsType = "tmpfs";
        options = [
          "mode=0755"
          "size=256m"
        ];
      };
      "/nix/store" = {
        device = "/dev/vda";
        fsType = "erofs";
        options = [ "ro" ];
        neededForBoot = true;
      };
    };

    # No networking at all: no interfaces, DHCP, resolver, firewall or daemon.
    networking = {
      hostName = "helix-ci-guest";
      useDHCP = false;
      dhcpcd.enable = false;
      useNetworkd = false;
      networkmanager.enable = false;
      firewall.enable = false;
      resolvconf.enable = false;
    };
    services = {
      resolved.enable = false;
      timesyncd.enable = false;
      nscd.enable = false;
      dbus.implementation = "broker";
    };

    # No logins: no getty, no emergency shell, every password locked.
    users = {
      mutableUsers = false;
      allowNoPasswordLogin = true;
      users.root.hashedPassword = "!";
      groups.ci.gid = ciUid;
      users.ci = {
        uid = ciUid;
        group = "ci";
        isSystemUser = true;
        home = "/var/empty";
        createHome = false;
        hashedPassword = "!";
        extraGroups = [ ];
      };
    };

    # No setuid or setgid binary anywhere: no wrappers, no sudo, no polkit.
    security = {
      enableWrappers = false;
      wrappers = lib.mkForce { };
      sudo.enable = false;
      sudo-rs.enable = false;
      polkit.enable = false;
    };

    environment.etc."helix-ci/recipes.json".source = recipesJson;

    systemd = {
      targets.getty.enable = false;
      enableEmergencyMode = false;
      services = {
        "serial-getty@".enable = false;
        "getty@".enable = false;
        "autovt@".enable = false;
        helix-ci-supervisor = {
          description = "Helix CI supervisor: run the named recipe, record, power off";
          wantedBy = [ "multi-user.target" ];
          after = [ "local-fs.target" ];
          path = [
            pkgs.util-linux
            pkgs.gitMinimal
          ];
          unitConfig = {
            SuccessAction = "poweroff-force";
            FailureAction = "poweroff-force";
          };
          serviceConfig = {
            Type = "oneshot";
            User = "root";
            Delegate = true;
            # The supervisor must survive to write the result.
            OOMScoreAdjust = -1000;
            StandardOutput = "journal+console";
            StandardError = "journal+console";
            ExecStart = lib.escapeShellArgs [
              "${pkgs.python312}/bin/python3"
              "-I"
              "-B"
              "${./supervisor.py}"
              "/etc/helix-ci/recipes.json"
              "/dev/vdb"
              "/dev/vdc"
              "/dev/ttyS0"
            ];
          };
        };
      };
    };
  };
}
