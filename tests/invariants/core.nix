context:
let
  inherit (context)
    config
    system
    release
    packageNames
    ;
in
assert config.system.nixos.release == release.nixosRelease;
assert config.system.stateVersion == release.stateVersion;
# Helix deliberately carries the qualified 620.70.06 driver ahead of the
# pinned Nixpkgs default; a Nixpkgs bump must not silently drop this override.
assert config.hardware.nvidia.package.version == "620.70.06";
assert config.hardware.nvidia.open;
assert config.nix.gc.automatic;
assert config.nix.gc.options == "--delete-older-than 14d";
assert config.nix.optimise.automatic;
# A reverted or forgotten configurationLimit silently regrows the boot menu.
# Both null AND the literal integer 0 mean unlimited here -- the builder
# substitutes null to 0 and then takes list[-0:], which Python evaluates as
# list[0:], the whole list (see docs/boot-menu.md) -- so 0 must be rejected
# explicitly; it is not a stricter limit than null, it is the same one.
assert config.boot.loader.systemd-boot.configurationLimit != null;
assert config.boot.loader.systemd-boot.configurationLimit != 0;
assert config.boot.loader.systemd-boot.configurationLimit <= 5;
# Local builds must never starve interactive work.
assert config.nix.daemonCPUSchedPolicy == "idle";
assert config.zramSwap.enable;
assert config.zramSwap.algorithm == "zstd";
assert config.zramSwap.memoryPercent == 50;
assert config.zramSwap.priority == 100;
assert config.systemd.oomd.enable;
assert config.systemd.oomd.enableRootSlice;
assert config.systemd.oomd.enableUserSlices;
assert !config.systemd.oomd.enableSystemSlice;
# 2026-12-22 global OOM (owner decisions 5 and 11): interactive Claude Code
# sessions share one bounded slice, and every local build is bounded with
# nix-daemon. Each ceiling, RAM plus the zram cost of its swap, leaves the
# desktop and games at least 16 GiB of the 31.25 GiB on its own; both at
# once do not.
assert
  let
    slice = config.systemd.user.slices.claude.sliceConfig;
  in
  slice.MemoryHigh == "10G"
  && slice.MemoryMax == "14G"
  && slice.MemorySwapMax == "1G"
  && slice.ManagedOOMMemoryPressure == "kill"
  && slice.ManagedOOMMemoryPressureLimit == "60%";
assert builtins.elem "claude" packageNames;
assert
  let
    daemon = config.systemd.services.nix-daemon.serviceConfig;
  in
  daemon.MemoryHigh == "10G" && daemon.MemoryMax == "12G" && daemon.MemorySwapMax == "3G";
assert builtins.elem "adwsteamgtk" packageNames;
assert builtins.elem "doomrunner" packageNames;
assert builtins.elem "gzdoom" packageNames;
assert builtins.elem "uzdoom" packageNames;
assert builtins.elem "heroic" packageNames;
assert builtins.elem "helix-fallout-london-setup" packageNames;
assert builtins.elem "protonplus" packageNames;
assert builtins.elem "protontricks" packageNames;
assert builtins.elem "goverlay" packageNames;
assert builtins.elem "lutris" packageNames;
assert builtins.elem "winetricks" packageNames;
assert builtins.elem "nix-output-monitor" packageNames;
assert builtins.elem "nvd" packageNames;
assert builtins.elem "helix-health" packageNames;
assert builtins.elem "helix-update" packageNames;
# Clean-main deployments must be possible without modifying Claude's
# uncommitted canonical checkout; the alternate path is declaratively present.
assert builtins.elem "helix-deploy-isolated" packageNames;
assert builtins.elem "helix-git-credential-repair" packageNames;
assert builtins.elem "gh" packageNames;
assert !(builtins.elem "zen-browser" packageNames);
assert builtins.elem "claude-code" packageNames;
# hamYak is declared from the reviewed vendored snapshot (owner decision 7).
assert builtins.elem "hamYak-desktop" packageNames;
assert builtins.elem "claude-agent-acp" packageNames;
assert builtins.elem "helix-zed-agent-setup" packageNames;
# `zed` must open the editor, not another package's `zed` CLI.
assert builtins.elem "zed" packageNames;
# NAS-internal backups must never be started by this sleeping workstation.
# In particular no persistent catch-up timer may quiesce media at login.
assert !(builtins.hasAttr "hamology-backup" config.systemd.services);
assert !(builtins.hasAttr "hamology-backup" config.systemd.timers);
assert !(builtins.hasAttr "hamology-backup" config.systemd.user.services);
assert !(builtins.hasAttr "hamology-backup" config.systemd.user.timers);
# No user lingering: it would start every user unit at boot without a login.
assert config.users.users.tristan.linger != true;
assert !(builtins.elem "codex-acp" packageNames);
assert builtins.elem "helix-theme" packageNames;
assert builtins.compareVersions system.pkgs.openclaw.version "2026.6.9" >= 0;
# OpenClaw writes beside its config; a /nix/store config path fails with EROFS.
assert
  !(system.pkgs.lib.hasPrefix builtins.storeDir config.systemd.user.services.openclaw-gateway.environment.OPENCLAW_CONFIG_PATH);
# Repository paths that configure commands run outside the OpenClaw sandbox.
assert builtins.all
  (
    path:
    builtins.elem "-/home/tristan/Projects/nixos-helix/${path}" config.systemd.user.services.openclaw-gateway.serviceConfig.ReadOnlyPaths
  )
  [
    ".git"
    ".vscode"
    ".zed"
    ".claude"
  ];
# The health gate covers every critical unit of the enabled features.
assert builtins.all (unit: builtins.elem unit config.helix.health.criticalUnits) [
  "sshd.service"
  "ollama.service"
  "netdata.service"
  "coolercontrold.service"
];
assert config.helix.health.criticalUserUnits == [ "openclaw-gateway.service" ];
# Unattended backups and maintenance must never fail silently.
assert builtins.all
  (unit: builtins.elem "helix-failure-alert@%n.service" config.systemd.services.${unit}.onFailure)
  [
    "restic-backups-helix"
    "nix-gc"
    "nix-optimise"
  ];
# Helix's own Restic timer is allowed to catch up after suspend. It waits
# briefly for the NAS share and never initiates an NAS media-stack operation.
assert
  builtins.any (system.pkgs.lib.hasInfix "helix-wait-for-nas") (
    system.pkgs.lib.toList config.systemd.services.restic-backups-helix.serviceConfig.ExecStartPre
  )
  && !(config.systemd.services.restic-backups-helix.serviceConfig ? Restart);
# NIX_PATH exposes the repository's pinned Nixpkgs, not a moving channel.
assert builtins.elem "nixpkgs=${import ../../nixpkgs.nix}" config.nix.nixPath;
# A bare nixos-rebuild must never build a mutable checkout or /etc/nixos
# (Operation Homecoming, 2026-12-20): <nixos-config> is the refusing guard,
# in NIX_PATH and in nix.conf alike.
assert
  let
    entries = builtins.filter (system.pkgs.lib.hasPrefix "nixos-config=") config.nix.nixPath;
  in
  builtins.length entries == 1
  && system.pkgs.lib.hasSuffix "-helix-bare-rebuild-guard.nix" (builtins.head entries)
  && config.nix.settings.nix-path == config.nix.nixPath;
# Routine backups go to the NAS, cover the unrecreatable state, and keep the
# password outside the store.
assert
  let
    backup = config.services.restic.backups.helix;
  in
  # Helix's backups share hamology's NAS backup directory, and a missing
  # repository is never silently recreated.
  system.pkgs.lib.hasPrefix "/mnt/infernalnexus/nas1/data/backups/" backup.repository
  && !backup.initialize
  && !(system.pkgs.lib.hasPrefix builtins.storeDir backup.passwordFile)
  && builtins.all (path: builtins.elem path backup.paths) [
    "/home/tristan"
    "/etc/nixos/secrets"
    "/etc/ssh"
  ];
# Golden recovery designation is explicit and must not advance by accident.
# The post-migration generation 82 passed an independent recovery boot/return.
# Keep the exact closure and GC root in sync with configuration.nix and
# docs/golden-baseline-gen82.md; these checks do not gate ordinary boot.
assert config.helix.goldenRecovery.enable;
assert
  config.helix.goldenRecovery.closure
  == "/nix/store/ln8f9sbkx7hc5wxlbp69waz73173sgfg-nixos-system-helix-26.05.12400.da6dc0e7b260";
assert config.helix.goldenRecovery.gcRoot == "/nix/var/nix/gcroots/helix-golden-gen82";
assert config.helix.goldenRecovery.profileName == "helix-golden";
assert builtins.elem "helix-golden-recovery-status" packageNames;
# Unfree software is allowed by name only, never wholesale.
assert !(config.nixpkgs.config.allowUnfree or false);
assert (config.nixpkgs.config.permittedInsecurePackages or [ ]) == [ ];
assert builtins.elem "evtest" packageNames;
assert config.environment.variables.EDITOR == "vim";
assert config.environment.variables.VISUAL == "vim";
assert builtins.any (name: builtins.match "vim.*" name != null) packageNames;
assert config.systemd.user.services."helix-git-credential-helper".serviceConfig.ExecStart != "";
true
