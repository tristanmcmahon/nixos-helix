# The Helix CI unit files (services/helix-ci.nix, services/helix-ci-shadow.nix)
# with helix.ci.enable, shadow mode and the
# increment 3 platform enabled, each followed by the platform drop-ins that
# systemd would apply to it (prefix directories, in file-name order), for
# scripts/checks/helix-ci.sh (`systemd-analyze verify`; review M5).
#
# Evaluation only: nothing is built. String context is discarded, so store
# paths named by ExecStart= are not realised and the check tolerates only
# "missing executable" findings for them.
let
  system = import <nixpkgs/nixos> {
    configuration =
      { lib, ... }:
      {
        imports = [ ../configuration.nix ];
        helix.ci = {
          enable = lib.mkForce true;
          platform.enable = lib.mkForce true;
          # Increment 4's shadow units (broker socket and service, poller,
          # download template, shadow service and timers) are verified too.
          shadow.enable = lib.mkForce true;
        };
      };
  };
  inherit (system) config;
  inherit (system.pkgs) lib;
  names = builtins.filter (
    name: lib.hasPrefix "helix-ci" name || lib.hasPrefix "helix-token-broker" name
  ) (builtins.attrNames config.systemd.units);
  dropIns = config.helix.ci.platform.dropIns;
  # `foo-.service.d` applies to every unit whose name starts `foo-`;
  # `foo@.service.d` to that template's instances; `foo.service.d` to itself.
  appliesTo =
    unit: path:
    let
      dir = lib.removeSuffix ".d" (builtins.head (lib.splitString "/" path));
      stem = lib.removeSuffix ".service" dir;
    in
    lib.hasSuffix ".service" unit
    && (dir == unit || (lib.hasSuffix "-" stem && lib.hasPrefix stem unit));
  dropInText =
    unit:
    lib.concatMapStrings (path: "\n" + dropIns.${path}) (
      lib.sort (a: b: baseNameOf a < baseNameOf b) (
        builtins.filter (appliesTo unit) (builtins.attrNames dropIns)
      )
    );
in
builtins.listToAttrs (
  map (name: {
    inherit name;
    value = builtins.unsafeDiscardStringContext (config.systemd.units.${name}.text + dropInText name);
  }) names
)
