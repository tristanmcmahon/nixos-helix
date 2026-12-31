# Every optional Helix feature can be disabled together, and disabling one
# removes its packages, services and storage initialisers.
let
  system = import <nixpkgs/nixos> {
    configuration =
      { lib, ... }:
      {
        imports = [ ../configuration.nix ];
        helix =
          lib.mapAttrs (_: _: { enable = lib.mkForce false; }) {
            workstation = null;
            development = null;
            gaming = null;
            localLlm = null;
            emulation = null;
            hamCade = null;
            monitoring = null;
            benchmark = null;
            # Arbitration is shipped on and requires the local LLM profile, so it is switched off with it.
            resources = null;
            # The read-only environment shadow logger (services/environment-shadow.nix).
            environmentShadow = null;
          }
          // {
            # hamComp's worker and workspace are optional features too; its
            # inference tier depends on the local LLM profile above.
            hamcomp = {
              workspace.enable = lib.mkForce false;
              compile.enable = lib.mkForce false;
              discovery = {
                enable = lib.mkForce false;
                inference.enable = lib.mkForce false;
                timer.enable = lib.mkForce false;
              };
            };
            # Helix CI is an optional feature that runs only under the
            # arbiter switched off above.
            ci = {
              enable = lib.mkForce false;
              platform.enable = lib.mkForce false;
            };
          };
      };
  };
  inherit (system) config;
  packageNames = map (package: package.pname or package.name or "") config.environment.systemPackages;
  absent = name: !(builtins.elem name packageNames);
in
# The system still evaluates completely, including its assertions.
assert builtins.isString config.system.build.toplevel.drvPath;
# workstation
assert absent "bottom" && absent "ripgrep" && absent "spotify" && absent "hamYak-desktop";
# development
assert absent "claude-code" && absent "codex" && absent "vscode" && absent "gcc-wrapper";
assert absent "claude" && !(config.systemd.user.slices ? claude);
# gaming
assert !config.programs.steam.enable && !config.hardware.graphics.enable32Bit;
assert !(config.systemd.services ? helix-doom-storage) && absent "gzdoom";
assert absent "lutris" && absent "winetricks";
# local LLM
assert !config.services.ollama.enable && !(config.systemd.services ? helix-ollama-model-storage);
# emulation
assert !(config.systemd.services ? helix-emulation-storage);
# benchmark
assert absent "helix-benchmark";
# hamComp worker, workspace and compile unit
assert !(config.systemd.services ? hamcomp-compile);
assert
  !(config.systemd.services ? hamcomp-discovery) && !(config.systemd.timers ? hamcomp-discovery);
assert
  !(config.systemd.services ? helix-hamcomp-workspace-image)
  && !(config.users.users ? hamcomp-discovery);
# Only the always-on units remain in the health gate.
assert config.helix.health.criticalUnits == [ "sshd.service" ];
# The recovery base survives with every feature disabled.
assert builtins.all (name: builtins.elem name packageNames) [
  "git"
  "vim"
  "curl"
];
true
