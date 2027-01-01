# Duke Nukem 3D: Atomic Edition (3D Realms, 1996) through EDuke32, the maintained Build-engine port, exactly as packaged in
# Helix's pinned Nixpkgs. The game data is the owner's eXoDOS copy, read as one exact named file (owner decision 7,
# 2026-12-31); hamComp supplies the SHA-1-verified archive per launch in its private runtime folder, this wrapper unpacks
# only DUKE3D.GRP beside it, and hamComp removes the whole folder after exit. Nothing proprietary enters the Nix store.
# EDuke32 keeps its settings and saves under $HOME/.config/eduke32: hamComp's per-game save tree.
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
  package = pkgs.writeShellApplication {
    name = "duke-nukem-3d";
    runtimeInputs = [ pkgs.coreutils pkgs.unzip ];
    text = ''
      zip="''${1:?hamComp passes the verified eXoDOS archive copy as the first argument}"
      shift
      run="$(dirname -- "$zip")"
      # Play: hamComp's private per-launch folder is writable and removed after exit. Smoke: that folder is mounted
      # read-only inside the sandbox, so unpack into a private temporary folder that vanishes with the sandbox.
      if [ -w "$run" ]; then dest="$run/data"; else dest="$(mktemp -d)/data"; fi
      mkdir -p "$dest"
      unzip -q -o -j "$zip" 'Duke3DAt/DUKE3D/DUKE3D.GRP' -d "$dest"   # the archive's SHA-1 is pinned: one named member
      [ -f "$dest/DUKE3D.GRP" ] || { echo "duke-nukem-3d: the archive has no DUKE3D.GRP" >&2; exit 1; }
      exec ${pkgs.eduke32}/bin/eduke32 -nosetup -j "$dest" -gamegrp DUKE3D.GRP "$@"
    '';
  };
}
