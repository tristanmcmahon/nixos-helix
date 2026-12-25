{
  config,
  lib,
  pkgs,
  ...
}:

lib.mkIf config.helix.workstation.enable {
  environment.systemPackages = with pkgs; [
    ghostty
    openclaw
    # The Signal and Google Chat messaging workspace (owner decision 7 of
    # 2026-12-22). Its state stays in the owner's home; this only installs it.
    (callPackage ../../packages/hamyak.nix { })
    # The Gaze estate dashboard (owner request 2026-12-25): four windows Gaze launches and binds itself.
    (callPackage ../../packages/helix-estate.nix { })

    unzip
    zip
    rsync

    ripgrep
    fd
    bat
    eza
    jq
    yq-go
    # One CPU/process monitor; nvtop covers the GPU (hardware-tools.nix).
    bottom
    fastfetch

    # Native Wayland clipboard tools. Keep macOS-compatible command names
    # below for muscle memory and scripts that already use pbcopy/pbpaste.
    wl-clipboard
  ];

  environment.shellAliases = {
    pbcopy = "wl-copy";
    pbpaste = "wl-paste";
  };
}
