let
  system = import <nixpkgs/nixos> { configuration = ../configuration.nix; };
  inherit (system) config;
  lib = system.pkgs.lib;
  release = import ../release.nix;
  localSsds = (import ../config/helix.nix).ssds;
  themePalette = (import ../config/theme/palettes.nix).base;
  mountOptions = [
    "noatime"
    "nofail"
    "x-systemd.device-timeout=5s"
  ];
  packageNames = map (package: package.pname or package.name or "") config.environment.systemPackages;
  infernalnexusMounts = builtins.filter (
    mount: mount.where == "/mnt/infernalnexus/nas1"
  ) config.systemd.mounts;
  infernalnexusAutomounts = builtins.filter (
    automount: automount.where == "/mnt/infernalnexus/nas1"
  ) config.systemd.automounts;
  infernalnexusMount = builtins.head infernalnexusMounts;
  infernalnexusAutomount = builtins.head infernalnexusAutomounts;
  infernalnexusOptions = builtins.filter builtins.isString (
    builtins.split "," infernalnexusMount.options
  );
  localSsdServiceName = ssd: "helix-storage-${ssd.id}-directories";
  localSsdServiceNames = map localSsdServiceName localSsds;
  configuredLocalSsdServiceNames = builtins.filter (
    name: lib.hasPrefix "helix-storage-" name && lib.hasSuffix "-directories" name
  ) (builtins.attrNames config.systemd.services);
  localSsdIsValid =
    ssd:
    let
      filesystem = config.fileSystems.${ssd.mountPoint};
      service = config.systemd.services.${localSsdServiceName ssd};
      mountUnit = "${lib.replaceStrings [ "/" ] [ "-" ] (lib.removePrefix "/" ssd.mountPoint)}.mount";
    in
    filesystem.device == "/dev/disk/by-label/${ssd.label}"
    && filesystem.fsType == "ext4"
    && filesystem.options == mountOptions
    && service.wantedBy == [ "multi-user.target" ]
    && builtins.elem mountUnit service.wants
    && builtins.elem mountUnit service.after
    && service.unitConfig.ConditionPathIsMountPoint == ssd.mountPoint
    && lib.hasInfix "mountpoint -q" service.script
    && lib.hasInfix ssd.mountPoint service.script
    && lib.hasInfix "${ssd.mountPoint}/data" service.script;
  context = {
    inherit
      config
      lib
      system
      release
      mountOptions
      localSsds
      localSsdIsValid
      configuredLocalSsdServiceNames
      localSsdServiceNames
      packageNames
      infernalnexusMounts
      infernalnexusAutomounts
      infernalnexusMount
      infernalnexusAutomount
      infernalnexusOptions
      themePalette
      ;
  };
in
import ./lib/named-checks.nix [
  {
    name = "core";
    value = import ./invariants/core.nix context;
  }
  {
    name = "monitoring";
    value = import ./invariants/monitoring.nix context;
  }
  {
    name = "storage";
    value = import ./invariants/storage.nix context;
  }
  {
    name = "desktop";
    value = import ./invariants/desktop.nix context;
  }
  {
    name = "steam-launch-safety";
    value = import ./invariants/steam-launch-safety.nix context;
  }
  {
    name = "emulation";
    value = import ./invariants/emulation.nix context;
  }
  {
    name = "llm";
    value = import ./invariants/llm.nix context;
  }
  {
    name = "network-security";
    value = import ./invariants/network-security.nix context;
  }
  {
    name = "hamcomp-discovery";
    value = import ./invariants/hamcomp-discovery.nix context;
  }
  {
    name = "hamcomp-compile";
    value = import ./invariants/hamcomp-compile.nix context;
  }
  {
    name = "helix-ci-image";
    value = import ./invariants/helix-ci-image.nix context;
  }
  {
    name = "virtualisation";
    value = import ./invariants/virtualisation.nix context;
  }
  {
    name = "helix-ci-platform";
    value = import ./invariants/helix-ci-platform.nix context;
  }
  {
    name = "helix-ci";
    value = import ./invariants/helix-ci.nix context;
  }
  {
    name = "helix-ci-shadow";
    value = import ./invariants/helix-ci-shadow.nix context;
  }
  {
    name = "gpu-power-limit";
    value = import ./invariants/gpu-power-limit.nix context;
  }
  {
    name = "environment-shadow";
    value = import ./invariants/environment-shadow.nix context;
  }
]
