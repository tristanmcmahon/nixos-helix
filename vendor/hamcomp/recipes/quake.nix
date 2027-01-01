# Quake (id Software, 1996) through Ironwail, the maintained high-performance QuakeSpasm descendant (original rules and
# look), exactly as packaged in Helix's pinned Nixpkgs. The game data is the owner's eXoDOS copy, read as one exact named
# file (owner decision 7, 2026-12-31); hamComp supplies the SHA-1-verified archive per launch in its private runtime
# folder, this wrapper unpacks only the two PAK files and, for the original Nine Inch Nails soundtrack, converts the CD
# image's audio tracks (bchunk) into the music folder Ironwail reads, then deletes the image. hamComp removes the whole
# folder after exit; nothing proprietary enters the Nix store. Ironwail keeps its settings and saves under $HOME/.ironwail:
# hamComp's per-game save tree.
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
    name = "quake";
    runtimeInputs = [ pkgs.bchunk pkgs.coreutils pkgs.unzip ];
    text = ''
      zip="''${1:?hamComp passes the verified eXoDOS archive copy as the first argument}"
      shift
      run="$(dirname -- "$zip")"
      # Play: hamComp's private per-launch folder is writable and removed after exit. Smoke: that folder is mounted
      # read-only inside the sandbox, so unpack into a private temporary folder that vanishes with the sandbox.
      if [ -w "$run" ]; then dest="$run/data"; else dest="$(mktemp -d)/data"; fi
      mkdir -p "$dest"
      mkdir -p "$dest/id1/music"
      # The archive's SHA-1 is pinned: named members only. Linux Quake engines look for lower-case id1/pak0.pak.
      unzip -q -o -j "$zip" 'Quake/QUAKE/ID1/PAK0.PAK' 'Quake/QUAKE/ID1/PAK1.PAK' -d "$dest/id1"
      mv -f -- "$dest/id1/PAK0.PAK" "$dest/id1/pak0.pak"
      mv -f -- "$dest/id1/PAK1.PAK" "$dest/id1/pak1.pak"
      # The soundtrack is best effort: any failure (a full runtime folder, a missing member) leaves no partial tracks and
      # the game still starts. Track 1 is data; tracks 2-11 are the soundtrack, written as track02.wav ... track11.wav.
      if ! { unzip -q -o -j "$zip" 'Quake/cd/Quake.bin' 'Quake/cd/Quake.cue' -d "$dest/cd" \
             && (cd "$dest/cd" && bchunk -w Quake.bin Quake.cue "$dest/id1/music/track" >/dev/null); }; then
        echo "quake: the soundtrack could not be converted; playing without music" >&2
        rm -f -- "$dest"/id1/music/track*.wav
      fi
      rm -rf -- "$dest/cd" "$dest/id1/music/track01.iso"
      exec ${pkgs.ironwail}/bin/ironwail -basedir "$dest" "$@"
    '';
  };
}
