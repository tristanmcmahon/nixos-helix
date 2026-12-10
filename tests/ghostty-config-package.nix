# Build only the small installed Ghostty configuration writer, never the
# full system closure. Mirrors tests/isolated-deploy-package.nix.
let
  system = import <nixpkgs/nixos> { configuration = ../configuration.nix; };
  packages = builtins.filter (
    package: (package.pname or package.name or "") == "helix-ghostty-config"
  ) system.config.environment.systemPackages;
in
assert builtins.length packages == 1;
builtins.head packages
