# Reviewed source and toolchain inputs for the supervised sm64ex pilot.
# Source hash and dependencies match Helix's pinned Nixpkgs package recipe.
# No ROM input enters the Nix store through this expression.
let
  pkgs = import (builtins.fetchTarball {
    url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
    sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
  }) { system = "x86_64-linux"; };
in {
  source = pkgs.fetchFromGitHub {
    owner = "sm64pc";
    repo = "sm64ex";
    rev = "d7ca2c04364a6dd0dac58b47151e04e26887e6f0";
    hash = "sha256-n3ecY97UB/fdTZpy78CB4DxyHyjK+L6AAuNpvnmVoss=";
  };
  shell = pkgs.mkShell {
    nativeBuildInputs = with pkgs; [ python3 pkg-config hexdump gnumake ];
    buildInputs = with pkgs; [ audiofile SDL2 libGL ];
  };
}
