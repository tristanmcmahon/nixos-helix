let
  pkgs = import <nixpkgs> { };
in
pkgs.mkShell {
  packages = with pkgs; [
    git
    # The reinstall restore test generates throwaway SSH host keys.
    openssh
    python3
    time
    nixfmt
    shellcheck
    deadnix
    statix
    # The deploy-integration fixture sandboxes real absolute paths
    # (/etc/helix) without root, the same technique used for the 26.11
    # bootloader builder qualification.
    bubblewrap
  ];
}
