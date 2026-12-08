# Trusted-side projection prototype. Evaluate only in a disposable evaluator.
# Hash projected values rather than printing potentially sensitive contents.
# This is explicitly a partial projection; it cannot establish equivalence of
# arbitrary NixOS evaluations or independently attest a candidate evaluation.
{ config }:
let
  hash = value: builtins.hashString "sha256" (builtins.toJSON value);
  units = builtins.mapAttrs (
    _: unit:
    hash {
      inherit (unit)
        enable
        text
        wantedBy
        requiredBy
        ;
      path = toString unit.unit;
    }
  );
  etc = builtins.mapAttrs (
    _: entry:
    hash {
      inherit (entry)
        enable
        target
        mode
        user
        group
        ;
      source = toString entry.source;
    }
  );
  # NixOS also exposes assembled activation scripts as strings. Hash those
  # as well as structured snippets, retaining dependency and dry-run metadata.
  activation = builtins.mapAttrs (_: entry: hash entry);
  cfg = config;
in
{
  version = 1;
  derivation = cfg.system.build.toplevel.drvPath;
  output = cfg.system.build.toplevel.outPath;
  sections = {
    system_units = units cfg.systemd.units;
    user_units = units cfg.systemd.user.units;
    etc = etc cfg.environment.etc;
    activation = activation cfg.system.activationScripts;
    packages = {
      ordered = hash (map toString cfg.environment.systemPackages);
    };
    boot = {
      loader = hash {
        inherit (cfg.boot.loader.systemd-boot) enable configurationLimit;
        inherit (cfg.boot.loader.efi) canTouchEfiVariables efiSysMountPoint;
      };
      kernel = hash {
        package = toString cfg.boot.kernelPackages.kernel;
        inherit (cfg.boot) kernelParams kernelModules blacklistedKernelModules;
      };
    };
    storage = {
      filesystems = hash cfg.fileSystems;
      swap = hash cfg.swapDevices;
    };
    network = {
      firewall = hash {
        inherit (cfg.networking.firewall) enable allowedTCPPorts allowedUDPPorts;
      };
      ssh = hash {
        inherit (cfg.services.openssh) enable ports;
      };
    };
    recovery = {
      golden = hash {
        inherit (cfg.helix.goldenRecovery)
          enable
          profileName
          closure
          gcRoot
          ;
      };
      state_version = hash cfg.system.stateVersion;
    };
  };
}
