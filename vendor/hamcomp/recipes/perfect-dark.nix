# Perfect Dark: the fgsfdsfgs/perfect_dark PC port exactly as packaged in Helix's
# pinned Nixpkgs (perfect_dark, romID ntsc-final). The port is licensed unfree, so
# only this one package is allowed. No ROM enters the Nix store: the port reads
# pd.ntsc-final.z64 from --basedir at run time (hamComp's per-launch ROM copy).
let
  pkgs =
    import
      (builtins.fetchTarball {
        url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
        sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
      })
      {
        system = "x86_64-linux";
        config.allowUnfreePredicate = p: (p.pname or "") == "perfect_dark";
      };
in
{
  package = pkgs.perfect_dark;
}
