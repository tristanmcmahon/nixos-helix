# The Helix CI unit files (services/helix-ci.nix) with helix.ci.enable forced
# on, for scripts/checks/helix-ci.sh (`systemd-analyze verify`; review M5).
# Building this builds both CI images and every ExecStart the units name.
let
  system = import <nixpkgs/nixos> {
    configuration =
      { lib, ... }:
      {
        imports = [ ../configuration.nix ];
        helix.ci.enable = lib.mkForce true;
      };
  };
  inherit (system.pkgs) lib linkFarm;
  names = builtins.filter (lib.hasPrefix "helix-ci") (builtins.attrNames system.config.systemd.units);
in
linkFarm "helix-ci-units" (
  map (name: {
    inherit name;
    path = "${system.config.systemd.units.${name}.unit}/${name}";
  }) names
)
