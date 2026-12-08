# Disposable runner only; no build or activation of this fixture.
{
  nixpkgsPath,
  configurationPath,
  mutated ? false,
  projection ? true,
}:
let
  system = import (builtins.toPath nixpkgsPath + "/nixos") {
    configuration =
      { lib, ... }:
      {
        imports = [ (builtins.toPath configurationPath) ];
        config = lib.mkIf mutated {
          systemd.services.helix-autonomy-fixture.script = "true";
          systemd.user.services.helix-autonomy-fixture.script = "true";
          environment.etc."helix-autonomy-fixture".text = "fixture";
        };
      };
  };
in
if projection then
  import ./project-options.nix { inherit (system) config; }
else
  system.config.system.build.toplevel
