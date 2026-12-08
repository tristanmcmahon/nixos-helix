# Never evaluate a proposed source on production or in the governor process.
# Paths are supplied by the evaluator, not selected by a candidate.
{
  nixpkgsPath,
  configurationPath,
}:
let
  system = import (builtins.toPath nixpkgsPath + "/nixos") {
    configuration = builtins.toPath configurationPath;
  };
in
import ./project-options.nix { inherit (system) config; }
