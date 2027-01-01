# Fallout (Interplay, 1997) through fallout-ce, the maintained open-source reimplementation of the original engine
# (original rules and look), as packaged in Helix's pinned Nixpkgs. fallout-ce's licence is the Sustainable Use License,
# which Nixpkgs marks unfree: owner decision 2027-01-01 allows exactly this one package (allowUnfreePredicate below,
# never blanket allowUnfree), subject to that licence. It is not in the binary cache, so it builds locally (small).
# The game data is the owner's eXoDOS copy, read as one exact named file (owner decision 7, 2026-12-31); hamComp supplies
# the SHA-1-verified archive per launch in its private runtime folder; this wrapper unpacks only MASTER.DAT, CRITTER.DAT
# and the patched DATA folder (which holds the music) beside it, and hamComp removes the whole folder after exit. Nothing
# proprietary enters the Nix store or the save tree. fallout-ce writes saves into its patches folder, so DATA/SAVEGAME is
# a link into hamComp's per-game save tree, as is the game's own fallout.cfg (preferences); the wrapper points the
# config's data paths at the unpacked files on every launch and keeps every other setting the owner has made.
let
  pkgs =
    import
      (builtins.fetchTarball {
        url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
        sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
      })
      {
        system = "x86_64-linux";
        # Owner decision 2027-01-01: exactly one unfree package, fallout-ce (Sustainable Use License).
        config.allowUnfreePredicate = pkg: (pkg.pname or "") == "fallout-ce";
      };
in
{
  package = pkgs.writeShellApplication {
    name = "fallout";
    runtimeInputs = [ pkgs.coreutils pkgs.gawk pkgs.unzip ];
    text = ''
      zip="''${1:?hamComp passes the verified eXoDOS archive copy as the first argument}"
      shift
      run="$(dirname -- "$zip")"
      # Play: hamComp's private per-launch folder is writable and removed after exit. Smoke: that folder is mounted
      # read-only inside the sandbox, so unpack into a private temporary folder that vanishes with the sandbox.
      if [ -w "$run" ]; then dest="$run/data"; else dest="$(mktemp -d)/data"; fi
      mkdir -p "$dest"
      # The archive's SHA-1 is pinned: named members only, no '..' or link members.
      unzip -q -o "$zip" 'fallout1/MASTER.DAT' 'fallout1/CRITTER.DAT' 'fallout1/DATA/*' -d "$dest"
      game="$dest/fallout1"
      [ -f "$game/MASTER.DAT" ] && [ -f "$game/CRITTER.DAT" ] || { echo "fallout: the archive has no Fallout data" >&2; exit 1; }
      home="$HOME/fallout1"
      mkdir -p "$home/SAVEGAME"
      rm -rf -- "$game/DATA/SAVEGAME"
      ln -s "$home/SAVEGAME" "$game/DATA/SAVEGAME"
      cfg="$home/fallout.cfg"
      # First launch: start from the game's own configuration (the owner's preferences live in it from then on).
      [ -f "$cfg" ] || unzip -p "$zip" 'fallout1/FALLOUT.CFG' > "$cfg"
      tmp="$(mktemp "$home/fallout.XXXXXX")"   # unique: two launches never share a temporary file
      # Only the data paths change. The file may use CRLF line endings: compare without the CR, keep each line's own ending.
      awk -v g="$game" '
        { l = $0; cr = ""; if (sub(/\r$/, "", l)) cr = "\r" }
        l ~ /^master_dat=/      { print "master_dat=" g "/MASTER.DAT" cr; next }
        l ~ /^critter_dat=/     { print "critter_dat=" g "/CRITTER.DAT" cr; next }
        l ~ /^master_patches=/  { print "master_patches=" g "/DATA" cr; next }
        l ~ /^critter_patches=/ { print "critter_patches=" g "/DATA" cr; next }
        l ~ /^music_path1=/     { print "music_path1=" g "/DATA/SOUND/MUSIC/" cr; next }
        l ~ /^music_path2=/     { print "music_path2=" g "/DATA/SOUND/MUSIC/" cr; next }
        { print }
      ' "$cfg" > "$tmp"
      mv -f -- "$tmp" "$cfg"
      cd "$home"   # fallout-ce reads and writes fallout.cfg in its working folder
      # The package's bin/fallout-ce launcher changes to its own XDG data folder and looks for the data there; this
      # wrapper has already placed everything, so it runs the engine itself from the save tree.
      exec ${pkgs.fallout-ce}/libexec/fallout-ce "$@"
    '';
  };
}
