# Star Wars: Dark Forces (LucasArts, 1995) through The Force Engine, the maintained Jedi-engine reimplementation, exactly as
# packaged in Helix's pinned Nixpkgs. The game data is the owner's eXoDOS copy, read as one exact named file (owner
# decision 7, 2026-12-31); hamComp supplies the SHA-1-verified archive per launch in its private runtime folder, this
# wrapper unpacks only the game's DARK folder beside it, and hamComp removes the whole folder after exit. Nothing
# proprietary enters the Nix store. The Force Engine keeps its settings and saves under $HOME/.local/share/TheForceEngine
# (hamComp's per-game save tree); the wrapper points its Dark Forces sourcePath at the unpacked folder on every launch,
# keeping every other setting the owner has made, and starts the game directly.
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
    name = "dark-forces";
    runtimeInputs = [ pkgs.coreutils pkgs.gawk pkgs.unzip ];
    text = ''
      zip="''${1:?hamComp passes the verified eXoDOS archive copy as the first argument}"
      shift
      run="$(dirname -- "$zip")"
      # Play: hamComp's private per-launch folder is writable and removed after exit. Smoke: that folder is mounted
      # read-only inside the sandbox, so unpack into a private temporary folder that vanishes with the sandbox.
      if [ -w "$run" ]; then dest="$run/data"; else dest="$(mktemp -d)/data"; fi
      mkdir -p "$dest"
      unzip -q -o "$zip" 'SWDForc/DARK/*' -d "$dest"   # the archive's SHA-1 is pinned: no '..' or link members
      game="$dest/SWDForc/DARK/"
      [ -f "$game/DARK.GOB" ] || { echo "dark-forces: the archive has no DARK.GOB" >&2; exit 1; }
      # The Force Engine creates its folder without parents and exits 1 when $HOME/.local/share does not exist yet.
      cfgdir="$HOME/.local/share/TheForceEngine"
      cfg="$cfgdir/settings.ini"
      mkdir -p "$cfgdir"
      if [ -f "$cfg" ]; then
        tmp="$(mktemp "$cfgdir/settings.XXXXXX")"   # unique: two launches never share a temporary file
        # Only the [Dark_Forces] section's sourcePath changes (other games' sections have their own). The Force Engine
        # writes the file with CRLF line endings: compare without the CR and keep each line's own ending. A section
        # without sourcePath gets one; a file without the section gets it appended.
        awk -v p="$game" '
          { l = $0; cr = ""; if (sub(/\r$/, "", l)) cr = "\r" }
          l ~ /^\[/ { if (s && !done) { print "sourcePath=\"" p "\"" cr; done = 1 } s = (l == "[Dark_Forces]"); if (s) seen = 1 }
          s && l ~ /^sourcePath=/ { print "sourcePath=\"" p "\"" cr; done = 1; next }
          { print }
          END { if (s && !done) print "sourcePath=\"" p "\"" cr; if (!seen) printf "[Dark_Forces]\nsourcePath=\"%s\"\n", p }
        ' "$cfg" > "$tmp"
        mv -f -- "$tmp" "$cfg"
      else
        # The Force Engine fills every setting not in the file with its own defaults.
        printf '[Dark_Forces]\nsourcePath="%s"\n' "$game" > "$cfg"
      fi
      exec ${pkgs.theforceengine}/bin/theforceengine -gDark "$@"
    '';
  };
}
