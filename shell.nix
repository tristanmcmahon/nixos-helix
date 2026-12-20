let
  pkgs = import <nixpkgs> { };
  # CI's loaded bwrap-userns-restrict AppArmor profile is attached to
  # Ubuntu's own packaged /usr/bin/bwrap specifically, not to a
  # Nixpkgs-built copy at an unrelated /nix/store path, so on a host that
  # already has it, the fixture must resolve that system binary, not
  # shadow it with one from here. Helix itself has no /usr/bin/bwrap at
  # all (confirmed directly: hamCade's own bubblewrap dependency is baked
  # into its own wrapped launcher's PATH, not exposed system-wide), so it
  # needs this package like any other host without one.
  hasSystemBwrap = builtins.pathExists "/usr/bin/bwrap";
in
pkgs.mkShell {
  packages =
    with pkgs;
    [
      git
      # The reinstall restore test generates throwaway SSH host keys.
      openssh
      python3
      # Runs the KWin controller and applet fixtures (scripts/checks/static.sh).
      nodejs
      time
      nixfmt
      shellcheck
      deadnix
      statix
    ]
    ++ lib.optional (!hasSystemBwrap) bubblewrap;
}
