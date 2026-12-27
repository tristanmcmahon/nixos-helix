# hamComp's unattended compile timer (charter hamComp/C11; owner decision 4 of
# 2026-12-22, "4 Yes, with conditions"): it runs only under the Helix gaming
# arbiter and pauses while the owner plays, under a hard memory cap and at idle
# CPU priority. It builds, verifies, stages and smokes reviewed game definitions
# (`hamcomp compile-pending`); playing, accepting and publishing stay with the
# owner. hamComp owns the behaviour; Helix owns only this unit.
#
# Disabled by default. The service runs as the owner, like an attended
# `hamcomp install`: it needs the owner's NAS mount, the verifier trust directory
# (which it never creates or widens) and the Nix daemon.
#
# How each condition holds:
# - arbiter: a root ExecCondition (`helix-resources admit`) and the gaming
#   inhibitor path gate every start. When a game starts, the arbiter itself
#   stops this unit (system/resources.nix passes --compile; the stop's SIGTERM
#   is forwarded to the build at once), and the command also re-reads the
#   arbiter (status, inhibitor and that its unit is active) before each game
#   and every 5 s during a build. The arbiter ignores processes inside this
#   unit's cgroup when it looks for games, so the headless smoke of a game
#   build can never look like the owner playing.
# - memory: MemoryMax and MemorySwapMax=0 are a hard cgroup cap on everything
#   that runs in this unit: hamComp, the source-route builds and rebuilds in
#   bubblewrap, and the headless smoke; systemd-oomd kills it first under
#   pressure. The cap does NOT cover work the Nix daemon does on the unit's
#   behalf (it runs in nix-daemon's cgroup); that work is bounded by
#   nix-daemon's own MemoryHigh/MemoryMax (services/maintenance.nix, owner
#   decision 11 of 2026-12-22). hamComp held every Nix-route definition
#   ("awaiting memory cap") until that cap existed; lifting the hold is
#   hamComp's change. What still reaches the daemon (fetching the pinned
#   source, realising the toolchain shell) is requested as one job with
#   `cores` threads, at nix-daemon's idle CPU policy (services/maintenance.nix).
# - CPU priority: SCHED_IDLE, CPUWeight=idle and Nice=19.
# - IO priority: not claimed. IOSchedulingClass=idle and IOWeight=1 are set,
#   but Helix's NVMe devices use the `none` I/O scheduler (see
#   services/maintenance.nix), which ignores both, and the workspace is a loop
#   device (scheduler `none`) whose I/O the loop driver re-issues to its SATA
#   SSD from its own context. Treat build I/O as unprioritised.
{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.helix.hamcomp.compile;
  helix = import ../config/helix.nix;
  hamcomp = pkgs.callPackage ../packages/hamcomp.nix { };
  # The reviewed snapshot the unit runs. Enabling before it carries the command
  # would only produce failing ticks, so evaluation refuses instead.
  vendoredHasCommand = lib.hasInfix ''"compile-pending"'' (
    builtins.readFile ../vendor/hamcomp/hamcomp/cli.py
  );
  buildLimits = pkgs.writeText "hamcomp-compile-nix.conf" ''
    max-jobs = 1
    cores = ${toString cfg.cores}
  '';
in
{
  options.helix.hamcomp.compile = {
    enable = lib.mkEnableOption "the hamComp unattended-compile service (build, verify, stage and smoke; never publishes)";
    timer.enable = lib.mkEnableOption "the hourly, arbiter-gated compile timer";
    memoryMax = lib.mkOption {
      type = lib.types.str;
      default = "8G";
      description = "Hard memory ceiling (cgroup MemoryMax) for the compile run; swap is disallowed.";
    };
    maxSeconds = lib.mkOption {
      type = lib.types.ints.between 600 14400;
      default = 10800;
      description = "Wall-clock budget of one run; a build still running at the end is terminated and counted as a failed attempt.";
    };
    commandAvailable = lib.mkOption {
      type = lib.types.bool;
      internal = true;
      default = vendoredHasCommand;
      description = "Whether the vendored hamComp snapshot carries `hamcomp compile-pending` (read from vendor/hamcomp; overridden only by the fail-closed invariant test).";
    };
    cores = lib.mkOption {
      type = lib.types.ints.between 1 16;
      default = 4;
      description = "Build threads requested of the Nix daemon for Nix-route builds (with max-jobs = 1).";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = config.helix.resources.enable;
        message = "helix.hamcomp.compile runs only under the Helix gaming arbiter (helix.resources.enable).";
      }
      {
        assertion = config.helix.hamcomp.workspace.enable;
        message = "helix.hamcomp.compile needs hamComp's fixed-size workspace (helix.hamcomp.workspace.enable).";
      }
      {
        assertion = cfg.commandAvailable;
        message = "vendor/hamcomp does not carry `hamcomp compile-pending` yet; bump the hamComp vendor snapshot first.";
      }
    ];

    systemd = {
      services.hamcomp-compile = {
        description = "hamComp unattended compile (build, verify, stage, smoke; never publishes)";
        after = [
          "helix-resource-arbiter.service"
          "network-online.target"
        ];
        wants = [ "network-online.target" ];
        # The owner's PATH as an attended `hamcomp install` sees it: nix-build,
        # nix-shell, nix-store, bwrap and python3 are reached through it.
        path = [
          "/run/wrappers"
          "/etc/profiles/per-user/${helix.user}"
          "/run/current-system/sw"
        ];
        # Client settings sent to the daemon for this run's Nix-route builds. A
        # file, not NIX_CONFIG: a newline cannot survive a unit's Environment=.
        environment.NIX_USER_CONF_FILES = "${buildLimits}";
        unitConfig = {
          # Never start while the root gaming inhibitor exists.
          ConditionPathExists = "!/run/helix-resources/gaming";
          RequiresMountsFor = [ "/mnt/hamcomp-workspace" ];
        };
        serviceConfig = {
          Type = "oneshot";
          User = helix.user;
          Group = helix.group;
          # Root, from the store, before anything runs: exit 1 (not idle, lease
          # held, arbiter inactive) skips this tick without a failure.
          ExecCondition = "+${config.helix.resources.command} admit";
          ExecStart = lib.concatStringsSep " " [
            "${hamcomp}/bin/hamcomp"
            "compile-pending"
            "--max-games 1"
            "--max-seconds ${toString cfg.maxSeconds}"
          ];
          # 2 is a recorded deferral or preemption: quiet by contract.
          SuccessExitStatus = 2;
          TimeoutStartSec = cfg.maxSeconds + 300;
          # On stop (the arbiter's, oomd's or the owner's), only the command gets
          # SIGTERM; it forwards it to its build group at once and removes the
          # unfinished stage before systemd kills the rest.
          KillMode = "mixed";
          TimeoutStopSec = "90s";

          # The owner's conditions: hard memory cap (this cgroup only; see the
          # header), idle CPU priority. The two IO settings have no effect on
          # Helix's NVMe (`none` scheduler); they claim nothing.
          MemoryMax = cfg.memoryMax;
          MemorySwapMax = "0";
          ManagedOOMMemoryPressure = "kill";
          CPUWeight = "idle";
          CPUSchedulingPolicy = "idle";
          Nice = 19;
          IOSchedulingClass = "idle";
          IOWeight = 1;

          StandardOutput = "journal";
          StandardError = "journal";
        };
      };

      timers.hamcomp-compile = lib.mkIf cfg.timer.enable {
        description = "Schedule hamComp unattended compile (hourly, only while the arbiter is idle)";
        wantedBy = [ "timers.target" ];
        # A wall-clock schedule, not OnBootSec/OnUnitInactiveSec: a start skipped by the
        # gaming Condition never makes the unit go inactive, so an inactivity-relative timer
        # would stop re-arming after one tick during a game; and an already-elapsed OnBootSec
        # would fire at once when the timer is first activated by a switch. A tick while a
        # run is still going is a no-op.
        timerConfig = {
          OnCalendar = "hourly";
          Persistent = false;
          RandomizedDelaySec = "5min";
          Unit = "hamcomp-compile.service";
        };
      };
    };
  };
}
