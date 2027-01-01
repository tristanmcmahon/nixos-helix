# X-COM: UFO Defense (MicroProse, 1994) through OpenXcom, the maintained open reimplementation, exactly as packaged in
# Helix's pinned Nixpkgs. OpenXcom needs the original game's data; hamComp supplies the owner's eXoDOS archive per launch
# (owner decision 7, 2026-12-31: exact named files), SHA-1-verified, in its private runtime folder; this wrapper unpacks
# only the game's data folder beside it and builds an OpenXcom data folder from OpenXcom's own common/standard data and
# that UFO folder. hamComp removes the whole folder after exit; nothing proprietary enters the Nix store. OpenXcom keeps
# its options and saves under XDG_DATA_HOME/XDG_CONFIG_HOME: hamComp's per-game save tree.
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
    name = "x-com-ufo-defense";
    runtimeInputs = [ pkgs.coreutils pkgs.unzip ];
    text = ''
      zip="''${1:?hamComp passes the verified eXoDOS archive copy as the first argument}"
      shift
      run="$(dirname -- "$zip")"
      # Play: hamComp's private per-launch folder is writable and removed after exit. Smoke: that folder is mounted
      # read-only inside the sandbox, so unpack into a private temporary folder that vanishes with the sandbox.
      if [ -w "$run" ]; then dest="$run/data"; else dest="$(mktemp -d)/data"; fi
      mkdir -p "$dest"
      unzip -q -o "$zip" 'XCOMUF/ufo/*' -d "$dest"   # the archive's SHA-1 is pinned: no '..' or link members
      ufo="$dest/XCOMUF/ufo"
      [ -d "$ufo/GEODATA" ] || { echo "x-com-ufo-defense: the archive has no X-COM data" >&2; exit 1; }
      data="$dest/openxcom"
      mkdir -p "$data"
      ln -sfn ${pkgs.openxcom}/share/openxcom/common "$data/common"
      ln -sfn ${pkgs.openxcom}/share/openxcom/standard "$data/standard"
      ln -sfn "$ufo" "$data/UFO"
      # OpenXcom will not create its options folder itself (first run: "Failed to save options.cfg").
      mkdir -p "''${XDG_CONFIG_HOME:-$HOME/.config}/openxcom"
      exec ${pkgs.openxcom}/bin/openxcom -data "$data" "$@"
    '';
  };
}
