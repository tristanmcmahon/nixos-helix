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
  ];
  # The deploy-integration fixture needs bwrap (not listed above): CI's
  # loaded bwrap-userns-restrict AppArmor profile is attached to Ubuntu's
  # own packaged /usr/bin/bwrap specifically, not to a Nixpkgs-built copy
  # at an unrelated /nix/store path, so the fixture must resolve the
  # system binary, not shadow it with one from here. Locally on Helix, the
  # system already provides bwrap (used elsewhere, e.g. hamCade) via the
  # same ambient-PATH fallthrough.
}
