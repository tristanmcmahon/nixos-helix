{ lib, ... }:

let
  helix = import ../config/helix.nix;
  # scripts/release-environment.sh exports the checkout's Git revision.
  revision = builtins.getEnv "HELIX_CONFIGURATION_REVISION";
  # What a bare `nixos-rebuild` (or anything else resolving <nixos-config>
  # from the system NIX_PATH) evaluates. It used to be the checkout itself,
  # so a bare rebuild deployed whatever that checkout happened to hold: on
  # 2026-12-20 it was 12-12 main, which would have silently removed a week
  # of deployed work. /etc/nixos holds only the installer's configuration.
  # It is a module with a failing assertion, not a bare throw, so that only
  # building a system fails:
  # `nixos-rebuild switch --rollback` first re-executes the pinned
  # nixos-rebuild built from this configuration (config.system.build.
  # nixos-rebuild) and must keep working (tests/bare-rebuild-guard.sh).
  bareRebuildGuard = builtins.toFile "helix-bare-rebuild-guard.nix" ''
    _: {
      # Assertions are checked only when a system (toplevel) is built.
      assertions = [
        {
          assertion = false;
          message = '''
            Helix: a bare `nixos-rebuild` (or <nixos-config> from NIX_PATH) cannot build a system.
            Deploy from a reviewed, clean checkout with:
              ${helix.checkout}/scripts/rebuild.sh {build|test|boot|switch}
            or `helix-update` for reviewed main. Those pass -I nixos-config explicitly
            and refuse a dirty or stale checkout. Do not use /etc/nixos.
            Rolling back still works: sudo nixos-rebuild switch --rollback
          ''';
        }
      ];
    }
  '';
  nixPath = [
    "nixpkgs=${import ../nixpkgs.nix}"
    "nixos-config=${bareRebuildGuard}"
  ];
in
{
  # Weekly maintenance runs unattended, so its failures raise an alert.
  helix.failureAlerts.units = [
    "nix-gc.service"
    "nix-optimise.service"
  ];

  # Firmware updates remain explicitly initiated through fwupdmgr.
  services.fwupd.enable = true;

  nix = {
    # Ad-hoc nix-shell and nix-build use the same pinned Nixpkgs as the
    # repository scripts, never a separately updated channel. A bare
    # nixos-rebuild is refused (bareRebuildGuard above).
    inherit nixPath;
    # Also in nix.conf: a root shell from sudo may not carry NIX_PATH, and Nix's
    # built-in default would then resolve nixos-config to /etc/nixos.
    settings.nix-path = nixPath;

    # Native NixOS garbage collection avoids a repository-owned generation
    # parser. Recent generations remain available through this age-based policy.
    gc = {
      automatic = true;
      dates = "weekly";
      persistent = true;
      randomizedDelaySec = "60min";
      options = "--delete-older-than 14d";
    };

    optimise = {
      automatic = true;
      dates = [ "weekly" ];
    };

    # Builds use only spare CPU, so a large local build (OpenClaw's Node, the
    # NVIDIA module after a kernel bump) cannot make the desktop, a game or a
    # local model stutter. On an otherwise idle machine they run at full speed.
    # The matching I/O class is not set: NVMe uses no I/O scheduler, so it
    # would have no effect.
    daemonCPUSchedPolicy = "idle";
  };

  # Every local build runs in nix-daemon's cgroup, so this bounds them all:
  # rebuilds, nix-build and work done for hamComp's compile unit (owner decision
  # 11 of 2026-12-22). MemoryHigh reclaims page cache and pushes anonymous
  # memory to zram first; up to 3G may be swapped (about 1 GiB of RAM with
  # zstd), so a build slightly above the line slows down rather than fails,
  # and on its own the daemon leaves the desktop and games at least 16 GiB.
  # It does not when a Claude session is at its ceiling too, which is exactly
  # the case of an agent running a build (profiles/development.nix). Only
  # beyond MemoryMax does the kernel kill, and then inside the daemon's
  # cgroup. A build that needs more (an uncached Node.js after a Nixpkgs bump
  # is the plausible case) can be rerun with `--max-jobs 1 --cores 4` (with
  # `cores = 0`, a single derivation still compiles with -j16), or the cap
  # lifted until the next boot with
  # `sudo systemctl set-property --runtime nix-daemon MemoryHigh=infinity MemoryMax=infinity`.
  systemd.services.nix-daemon.serviceConfig = {
    MemoryHigh = "10G";
    MemoryMax = "12G";
    MemorySwapMax = "3G";
  };

  environment.etc."helix/configuration-revision" = lib.mkIf (revision != "") {
    text = revision + "\n";
  };
}
