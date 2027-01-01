# The Ultimate DOOM (id Software, 1995) through Crispy Doom, the vanilla-faithful Doom port (original rules, demos and look, at higher resolution),
# exactly as packaged in Helix's pinned Nixpkgs. The IWAD is the owner's eXoDOS copy, read as one exact named file
# (owner decision 7, 2026-12-31); hamComp supplies the SHA-1-verified archive per launch in its private runtime folder,
# this wrapper unpacks only the IWAD beside it, and hamComp removes the whole folder after exit. Nothing proprietary
# enters the Nix store. Crispy Doom keeps its settings and saves under XDG_DATA_HOME: hamComp's per-game save tree.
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
    name = "ultimate-doom";
    runtimeInputs = [ pkgs.coreutils pkgs.unzip ];
    text = ''
      zip="''${1:?hamComp passes the verified eXoDOS archive copy as the first argument}"
      shift
      run="$(dirname -- "$zip")"
      # Play: hamComp's private per-launch folder is writable and removed after exit. Smoke: that folder is mounted
      # read-only inside the sandbox, so unpack into a private temporary folder that vanishes with the sandbox.
      if [ -w "$run" ]; then dest="$run/data"; else dest="$(mktemp -d)/data"; fi
      mkdir -p "$dest"
      unzip -q -o -j "$zip" 'UltDoom/DOOM.WAD' -d "$dest"   # the archive's SHA-1 is pinned: one named member, no paths
      [ -f "$dest/DOOM.WAD" ] || { echo "ultimate-doom: the archive has no DOOM.WAD" >&2; exit 1; }
      exec ${pkgs.crispy-doom}/bin/crispy-doom -iwad "$dest/DOOM.WAD" "$@"
    '';
  };
}
