# Never evaluate a proposed source on production or in the governor process.
# Paths are supplied by the evaluator, not selected by a candidate.
{
  nixpkgsPath,
  configurationPath,
}:
let
  system = import (/. + nixpkgsPath + "/nixos") {
    configuration = /. + configurationPath;
  };
in
import ./project-options.nix { inherit (system) config; }
