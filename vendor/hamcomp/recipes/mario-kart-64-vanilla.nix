# Mario Kart 64, vanilla: the North American cartridge as released, run unmodified on accurate emulation (ares, from Helix's
# pinned Nixpkgs) through the shared emulator route in lib/ares-route.nix. No ROM enters the Nix store: hamComp
# copies the owner's verified cartridge data in per launch and removes it after exit.
let
  pkgs =
    import
      (builtins.fetchTarball {
        url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
        sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
      })
      { system = "x86_64-linux"; };
in
{
  package = import ./lib/ares-route.nix {
    inherit pkgs;
    name = "mario-kart-64-vanilla";
    system = "Nintendo 64";
  };
}
