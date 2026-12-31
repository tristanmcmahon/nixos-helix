{
  config,
  lib,
  pkgs,
  ...
}:

let
  release = import ./release.nix;
  infernalnexus = import ./config/infernalnexus.nix;
in
{
  # A NixOS configuration is assembled by importing modules. Each module below
  # contributes option values to one combined system configuration; file order
  # does not imply service start order.
  imports = [
    # This is Helix's real generated hardware module. It owns filesystems,
    # boot-critical modules, the platform, and CPU microcode selection.
    ./hardware-configuration.nix

    ./hardware/nvidia.nix
    ./hardware/audio.nix
    ./hardware/bluetooth.nix
    ./hardware/controllers.nix
    ./hardware/firmware.nix
    ./hardware/corsair-k70.nix

    ./desktop/plasma.nix
    ./desktop/power-management.nix
    ./desktop/applications.nix
    ./desktop/fonts.nix
    ./desktop/ghostty.nix
    ./desktop/hamshell.nix
    ./desktop/browsers.nix
    ./desktop/onepassword.nix
    ./desktop/theme.nix

    ./shell/modern-bash.nix
    ./shell/git.nix

    ./system/boot.nix
    ./system/golden-recovery.nix
    ./system/hosts.nix
    ./system/networking.nix
    ./system/nas.nix
    ./system/storage.nix
    ./system/users.nix
    ./system/locale.nix
    ./system/memory-pressure.nix
    ./system/resources.nix
    ./system/virtualisation.nix
    ./system/commands.nix
    ./services/maintenance.nix
    ./services/backup.nix
    ./services/monitoring.nix
    ./services/netdata.nix
    ./services/hamsteam.nix
    ./services/failure-alerts.nix
    ./services/openclaw.nix
    ./services/hamcomp-discovery.nix
    ./services/hamcomp-workspace.nix
    ./services/hamcomp-compile.nix
    ./services/helix-ci-platform.nix
    ./services/helix-ci.nix
    ./services/helix-ci-shadow.nix
    ./services/gpu-power-limit.nix
    ./services/environment-shadow.nix
    ./services/openssh.nix

    # Feature profiles. Each declares a helix.<feature>.enable option; the
    # choices below, not this import list, decide what Helix includes.
    ./profiles/workstation.nix
    ./profiles/development.nix
    ./profiles/gaming.nix
    ./profiles/hamcade.nix
    ./profiles/emulation.nix
    ./profiles/local-llm.nix
    ./profiles/benchmark.nix

    # The deliberately small package set needed on every Helix installation.
    ./packages/base.nix
    ./packages/openclaw.nix
  ];

  helix = {
    workstation.enable = true;
    development.enable = true;
    gaming.enable = true;
    localLlm.enable = true;
    emulation.enable = true;
    hamCade.enable = true;
    monitoring.enable = true;
    benchmark.enable = true;

    # Owner-startable NVIDIA power limit, 250-360 W, for the unattended power
    # profile and the environment governor (services/gpu-power-limit.nix,
    # docs/gpu-power-limit.md). Volatile: every boot restores the card default.
    gpuPowerLimit.enable = true;

    # Background shadow logging for the environment governor (owner decision 2027-01-01, item 4;
    # docs/environment-governor.md). Read-only and never actuates; set false to stop and remove it.
    environmentShadow.enable = true;

    # Gaming-first arbitration of local inference (docs/resource-arbitration.md). Production-on: the owner's engineering factory
    # starts work only when `helix-resources status` is exactly idle, so without the arbiter local engineering stops and
    # a game no longer preempts Ollama. Set false to return to the previous behaviour.
    resources.enable = true;

    # hamComp's bounded discovery worker. Physically commissioned 2026-12-13
    # (containment matrix, sandbox probe, gate, one attended tick, local
    # inference); see docs/hamcomp-discovery.md. The qualification marker binds
    # the exact worker closure, so a change to its code, sandbox or rules needs
    # `hamcomp-discovery-accept` again; this block does not change that closure.
    hamcomp = {
      workspace.enable = true;
      discovery = {
        enable = true;
        inference.enable = true;
        timer.enable = true;
        bloodborne.enable = true;
      };
      # The unattended compile service (services/hamcomp-compile.nix; owner
      # decision 4, and "turn on the compile timer" of 2026-12-22). The timer is
      # enabled only after the owner's attended first run of the service
      # (Operation Arcade, DAOT VI, hamLife#700).
      compile = {
        enable = true;
        timer.enable = true;
      };
    };

    # Helix CI (Operation Captive Power, owner decision D3): the host platform
    # (services/helix-ci-platform.nix: slices, admission, gaming preemption,
    # suspend safety, the fixed scratch image and recovery) and the jailed
    # launcher (services/helix-ci.nix). Nothing runs by itself: every job is an
    # owner command. Keep enabled only after helix-ci-activation-check prints
    # PASS (docs/helix-ci.md); set both false and switch to roll back.
    ci = {
      platform.enable = true;
      enable = true;
    };

    # Helix is the first client of the Pi-hole on infernalnexus. This is a
    # workstation-local DNS policy only; it does not alter router or LAN DNS.
    networking.pihole = {
      enable = true;
      address = infernalnexus.host;
    };

    # Generation 82: physically boot-tested as the independent golden-next
    # recovery entry on 2026-12-07. See docs/golden-baseline-gen82.md.
    # Advance only after a new candidate's attended, real boot qualification.
    goldenRecovery = {
      enable = true;
      closure = "/nix/store/ln8f9sbkx7hc5wxlbp69waz73173sgfg-nixos-system-helix-26.05.12400.da6dc0e7b260";
      gcRoot = "/nix/var/nix/gcroots/helix-golden-gen82";
    };
  };

  # Unfree software is allowed by name, so each new unfree package is a
  # deliberate choice: evaluation refuses anything not listed here.
  nixpkgs.config.allowUnfreePredicate =
    pkg:
    let
      names = [
        (lib.getName pkg)
        (builtins.parseDrvName (pkg.name or "")).name
      ];
      allowed = [
        # NVIDIA driver and settings (hardware/nvidia.nix)
        "nvidia-x11"
        "nvidia-settings"
        # Desktop applications
        "1password"
        "1password-cli"
        "google-chrome"
        "obsidian"
        "plex-desktop"
        "spotify"
        "vscode"
        "claude-code"
        # Gaming and emulation
        "steam"
        "steam-unwrapped"
        "rpcs3"
        # Netdata's bundled dashboard
        "netdata"
      ];
      # CUDA, for the CUDA build of Ollama (profiles/local-llm.nix); its
      # library names carry the CUDA version, so allow the family.
      isCuda = name: name == "cuda-merged" || builtins.match "cuda[0-9.]+-.*" name != null;
    in
    builtins.any (name: builtins.elem name allowed || isCuda name) names;

  # This is the compatibility floor from Helix's 26.05 fresh installation,
  # not the currently selected channel. Keep it unchanged across upgrades.
  system.stateVersion = release.stateVersion;

  assertions = [
    {
      assertion = config.system.nixos.release == release.nixosRelease;
      message = ''
        Helix requires NixOS ${release.nixosRelease}.
        The selected Nixpkgs reports NixOS ${config.system.nixos.release}.
      '';
    }
    {
      assertion = builtins.compareVersions pkgs.openclaw.version "2026.6.9" >= 0;
      message = "Helix requires the reviewed stable OpenClaw pin at 2026.6.9 or newer.";
    }
  ];
}
