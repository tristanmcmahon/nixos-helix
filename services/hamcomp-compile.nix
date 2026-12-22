# hamComp's unattended compile timer (charter hamComp/C11; owner decision 4 of
# 2026-12-22, "4 Yes, with conditions"): it runs only under the Helix gaming
# arbiter and pauses while the owner plays, under a hard memory cap and at idle
# CPU and IO priority. It builds, verifies, stages and smokes reviewed game
# definitions (`hamcomp compile-pending`); playing, accepting and publishing stay
# with the owner. hamComp owns the behaviour; Helix owns only this unit.
#
# Disabled by default. The service runs as the owner, like an attended
# `hamcomp install`: it needs the owner's NAS mount, the verifier trust directory
# (which it never creates or widens) and the Nix daemon.
#
# How each condition holds:
# - arbiter: a root ExecCondition (`helix-resources admit`) and the gaming
#   inhibitor path gate every start; the command itself re-reads the arbiter
#   before each game and every 5 s during a build and terminates the build when
#   it is not idle (no half-built stage is left; no attempt is consumed).
# - memory: MemoryMax and MemorySwapMax=0 are a hard cgroup cap on everything
#   the command runs itself (hamComp, the sandboxed source builds, the headless
#   smoke), with systemd-oomd killing it first under pressure. Nix-route builds
#   run inside nix-daemon's cgroup, not this one; they are limited to one job and
#   `cores` threads, run at nix-daemon's idle CPU policy (services/maintenance.nix)
#   and stop when the command terminates its nix-build client.
# - priority: SCHED_IDLE, CPUWeight=idle, Nice=19 and the idle IO class.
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
  vendoredCli = builtins.readFile ../vendor/hamcomp/hamcomp/cli.py;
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
        assertion = lib.hasInfix ''"compile-pending"'' vendoredCli;
        message = "vendor/hamcomp does not carry `hamcomp compile-pending` yet (hamComp#60); bump the hamComp vendor snapshot first.";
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
          # On stop, only the command gets SIGTERM; it terminates its build
          # group and removes the unfinished stage before systemd kills the rest.
          KillMode = "mixed";
          TimeoutStopSec = "90s";

          # The owner's conditions: hard memory cap, idle priority.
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
        timerConfig = {
          OnBootSec = "30min";
          OnUnitInactiveSec = "1h";
          RandomizedDelaySec = "5min";
          Unit = "hamcomp-compile.service";
        };
      };
    };
  };
}
