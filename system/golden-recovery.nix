{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.helix.goldenRecovery;
  statusScript = pkgs.writeShellApplication {
    name = "helix-golden-recovery-status";
    runtimeInputs = with pkgs; [
      coreutils
      gnugrep
      gnused
      nix
    ];
    text = ''
      golden_profile_name=${lib.escapeShellArg cfg.profileName}
      golden_closure=${lib.escapeShellArg cfg.closure}
      golden_gc_root=${lib.escapeShellArg cfg.gcRoot}
    ''
    + builtins.readFile ../scripts/golden-profile-generation.sh
    + builtins.readFile ../scripts/golden-boot-entry.sh
    + builtins.readFile ../scripts/helix-golden-recovery-status.sh;
  };
in
{
  # A permanently protected, independently bootable NixOS generation,
  # separate from the ordinary rolling previous-generation fallback
  # (helix-known-good) and from normal 14-day generation GC. Replacing it
  # requires explicit owner authorisation: this module only ever records
  # whichever closure the owner has deliberately designated, never infers
  # or advances it itself. See docs/golden-baseline-gen82.md for the
  # current baseline's full provenance and how to replace it.
  #
  # The mechanism is the systemd-boot-builder's own named sub-profile
  # support (/nix/var/nix/profiles/system-profiles/<name>): any generation
  # registered there gets a permanent, uniquely-named boot entry that
  # every future bootloader regeneration preserves regardless of the main
  # `system` profile's generation count or age, with no new daemon and no
  # custom boot-entry scripting. Creating/updating that profile and
  # regenerating the bootloader both need root, so this module only
  # declares the intended state and reports on it; it does not create the
  # profile itself (see docs/golden-baseline-gen82.md for the commands).
  options.helix.goldenRecovery = {
    enable = lib.mkEnableOption "reporting for Helix's permanently protected golden recovery baseline";

    profileName = lib.mkOption {
      type = lib.types.str;
      default = "helix-golden";
      description = ''
        Name of the system-profiles sub-profile carrying the golden
        recovery generation. One stable name, re-pointed rather than
        multiplied when the owner authorises a new baseline.
      '';
    };

    closure = lib.mkOption {
      type = lib.types.path;
      description = ''
        The exact Nix store closure currently designated as the golden
        recovery baseline. Update only together with gcRoot, the Git tag
        and docs/golden-baseline-gen82.md, with explicit owner approval.
      '';
    };

    gcRoot = lib.mkOption {
      type = lib.types.str;
      default = "/nix/var/nix/gcroots/helix-golden-gen82";
      description = "Path of the permanent GC root protecting the current golden closure.";
    };
  };

  config = lib.mkIf cfg.enable {
    environment.systemPackages = [ statusScript ];
  };
}
