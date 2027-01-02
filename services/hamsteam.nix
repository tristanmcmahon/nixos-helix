{ pkgs, ... }:

let
  helix = import ../config/helix.nix;
  inherit (helix) user home;
  repo = "${home}/Projects/hamSteam"; # legacy checkout: used only by the one-time unit-link cleanup below

  # The code is the vendored snapshot pinned in vendor/sources.json, so what runs is an exact reviewed
  # commit, never whatever the development checkout happens to hold. Update it with
  # ./scripts/vendor-sync.sh hamsteam <commit>.
  code = ../vendor/hamsteam;
  entrypoint = "${code}/hamsteam.py";

  # Policy (hamsteam.toml, overrides.toml) and runtime state live in one owner-managed root outside
  # this public repository and outside the checkout. hamSteam already resolves this location.
  # scripts/hamsteam-migrate-root.sh moves an existing checkout root here. Until that runs the service
  # does nothing (ConditionPathExists), so maintenance fails safe instead of running without policy.
  root = "${home}/.config/hamsteam";

  # Attended commands use the same pinned code and root as the service.
  hamsteamCli = pkgs.writeShellScriptBin "hamsteam" ''
    export HAMSTEAM_ROOT="''${HAMSTEAM_ROOT:-${root}}"
    exec ${pkgs.python3}/bin/python3 ${entrypoint} "$@"
  '';
in
{
  # nixos-helix owns hamSteam's lifecycle and its pinned code; this module owns when and how its quiet
  # maintainer runs.
  environment.systemPackages = [ hamsteamCli ];

  systemd.user.services.hamsteam-maintain = {
    description = "hamSteam quiet Steam storage maintenance";

    unitConfig = {
      ConditionUser = user;
      ConditionPathExists = "${root}/hamsteam.toml";
    };

    # Let the NixOS systemd module construct PATH rather than overriding its
    # built-in user-unit PATH environment value.
    path = [
      pkgs.bash
      pkgs.coreutils
      pkgs.procps
      pkgs.python3
      pkgs.steam
      pkgs.util-linux
    ];

    environment.HOME = home;

    serviceConfig = {
      Type = "oneshot";
      WorkingDirectory = root;
      ExecStart = "${pkgs.python3}/bin/python ${entrypoint} service --root ${root}";

      # Storage housekeeping should always yield to interactive work and games.
      Nice = 19;
      CPUSchedulingPolicy = "batch";
      CPUWeight = 1;
      IOSchedulingClass = "idle";
      IOSchedulingPriority = 7;
      IOWeight = 1;
      OOMScoreAdjust = 500;

      # Healthy no-op runs are silent. The service itself emits only maintenance
      # summaries and safety/errors on stderr. Do not isolate /tmp here: the
      # Steam launcher/client may use local IPC there when accepting commands.
      StandardOutput = "null";
      StandardError = "journal";
      TimeoutStartSec = "4h";

      NoNewPrivileges = true;
      ProtectClock = true;
      ProtectControlGroups = true;
      ProtectKernelLogs = true;
      ProtectKernelModules = true;
      ProtectKernelTunables = true;
      RestrictSUIDSGID = true;
    };
  };

  systemd.user.timers.hamsteam-maintain = {
    description = "Periodically offer hamSteam a quiet maintenance window";
    wantedBy = [ "timers.target" ];

    unitConfig.ConditionUser = user;

    timerConfig = {
      OnStartupSec = "15min";
      OnUnitInactiveSec = "4h";
      RandomizedDelaySec = "45min";
      AccuracySec = "15min";
      Persistent = true;
      Unit = "hamsteam-maintain.service";
    };
  };

  # One-time ownership migration. The earlier hamSteam installer placed repo
  # symlinks in ~/.config/systemd/user, which outrank /etc/systemd/user. Match
  # the raw absolute target so cleanup also works after the repo-owned unit files
  # have disappeared and the links are dangling.
  system.activationScripts.hamsteamLegacyUserUnitCleanup.text = ''
    legacy_dir=${home}/.config/systemd/user
    for relative in \
      hamsteam-maintain.service \
      hamsteam-maintain.timer \
      timers.target.wants/hamsteam-maintain.timer; do
      path="$legacy_dir/$relative"
      if [ -L "$path" ]; then
        target="$(${pkgs.coreutils}/bin/readlink "$path" || true)"
        case "$target" in
          ${repo}/systemd/hamsteam-maintain.service|${repo}/systemd/hamsteam-maintain.timer)
            ${pkgs.coreutils}/bin/rm -f "$path"
            ;;
        esac
      fi
    done
  '';
}
