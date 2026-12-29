# The Legend of Zelda: Majora's Mask through 2 Ship 2 Harkinian 5.0.1 exactly as
# packaged in Helix's pinned Nixpkgs (assets are extracted from the ROM at run
# time, so no ROM enters the Nix store; Zelda64Recomp's Nixpkgs package needs the
# ROM at build time instead, against hamComp's rule). Nixpkgs licenses it unfree
# ("reverse engineering"), so only this one package is allowed.
#
# The entrypoint is a small launcher (hamComp needs a real file; Nixpkgs' bin/2s2h
# is a symlink). It pins the game and itself to one data directory,
# SHIP_HOME = $HOME/.local/share/2ship (HOME is the game's NAS save directory), and
# forwards hamComp's per-launch ROM copy (the first argument) only when there is no
# usable mm.o2r for THIS build: it must open as a zip (a half-written one does not)
# and the stamp must name this package; an unreadable archive is removed first, and
# one made by another build is moved aside (.previous) so it extracts afresh.
# 2 Ship then extracts from the argument directly (no file picker). No symlinks: the
# NAS share has none.
let
  pkgs =
    import
      (builtins.fetchTarball {
        url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
        sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
      })
      {
        system = "x86_64-linux";
        config.allowUnfreePredicate = p: (p.pname or "") == "2ship2harkinian";
      };
in
{
  package = pkgs.writeShellApplication {
    name = "majoras-mask";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.unzip
    ];
    text = ''
      rom="''${1:?hamComp passes the ROM copy as the first argument}"
      shift
      export XDG_DATA_HOME="$HOME/.local/share"
      export SHIP_HOME="$XDG_DATA_HOME/2ship"
      mkdir -p "$SHIP_HOME"
      stamp="$SHIP_HOME/.hamcomp-archive"
      build="${pkgs._2ship2harkinian}"
      usable() { [ -s "$1" ] && unzip -qql "$1" >/dev/null 2>&1; }
      if usable "$SHIP_HOME/mm.o2r" && [ "$(cat "$stamp" 2>/dev/null)" = "$build" ]; then
        exec "$build/2s2h/2s2h.elf" "$@"
      fi
      # No usable archive for THIS build: an unreadable one is removed, and one made by another
      # build is moved aside (kept as .previous), so 2 Ship extracts afresh with no prompt.
      if [ -e "$SHIP_HOME/mm.o2r" ]; then
        if usable "$SHIP_HOME/mm.o2r"; then
          mv -f -- "$SHIP_HOME/mm.o2r" "$SHIP_HOME/mm.o2r.previous"
        else
          rm -f -- "$SHIP_HOME/mm.o2r"
        fi
      fi
      printf '%s\n' "$build" > "$stamp"
      exec "$build/2s2h/2s2h.elf" "$rom" "$@"
    '';
  };
}
