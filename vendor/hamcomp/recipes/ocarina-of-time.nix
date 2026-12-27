# The Legend of Zelda: Ocarina of Time through Ship of Harkinian (HarbourMasters/
# Shipwright 9.3.1) exactly as packaged in Helix's pinned Nixpkgs. Ship of
# Harkinian is licensed unfree, so only this one package is allowed. No ROM enters
# the Nix store.
#
# The entrypoint is a small launcher (hamComp needs a real file, and Nixpkgs'
# bin/soh is a symlink). hamComp sets HOME (and XDG_DATA_HOME) to the game's NAS
# save directory; the launcher pins both the game and itself to one data directory,
# SHIP_HOME = $HOME/.local/share/soh (Ship of Harkinian otherwise follows
# XDG_DATA_HOME), so the check below always looks where the game writes.
#
# hamComp passes its per-launch ROM copy as the first argument. It is forwarded only
# when there is no usable archive for THIS build: oot.o2r (or oot-mq.o2r) must open
# as a zip (a half-written one does not) and the stamp must name this package. An
# unreadable archive is removed and one from another build moved aside (.previous),
# then Ship of Harkinian 9.3.1 extracts afresh from the argument (no file picker, no
# "extract again?"). Otherwise the game starts with no ROM. The NAS share has no
# symlinks; nothing here makes one.
let
  pkgs =
    import
      (builtins.fetchTarball {
        url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
        sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
      })
      {
        system = "x86_64-linux";
        config.allowUnfreePredicate = p: (p.pname or "") == "shipwright";
      };
in
{
  package = pkgs.writeShellApplication {
    name = "ocarina-of-time";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.unzip
    ];
    text = ''
      rom="''${1:?hamComp passes the ROM copy as the first argument}"
      shift
      export XDG_DATA_HOME="$HOME/.local/share"
      export SHIP_HOME="$XDG_DATA_HOME/soh"
      mkdir -p "$SHIP_HOME"
      stamp="$SHIP_HOME/.hamcomp-archive"
      build="${pkgs.shipwright}"
      usable() { [ -s "$1" ] && unzip -qql "$1" >/dev/null 2>&1; }
      # Fast path: this build's stamp, at least one usable archive, and no damaged one beside it.
      ok=0
      bad=0
      for archive in oot.o2r oot-mq.o2r; do
        if [ -e "$SHIP_HOME/$archive" ]; then
          if usable "$SHIP_HOME/$archive"; then ok=1; else bad=1; fi
        fi
      done
      if [ "$ok" = 1 ] && [ "$bad" = 0 ] && [ "$(cat "$stamp" 2>/dev/null)" = "$build" ]; then
        exec "$build/lib/soh.elf" "$@"
      fi
      # Otherwise: an unreadable archive is removed; a usable one made by another build is moved
      # aside (kept as .previous), so the game extracts afresh with no prompt. A usable archive
      # already stamped for this build is kept.
      current=0
      if [ "$(cat "$stamp" 2>/dev/null)" = "$build" ]; then current=1; fi
      for archive in oot.o2r oot-mq.o2r; do
        if [ -e "$SHIP_HOME/$archive" ]; then
          if usable "$SHIP_HOME/$archive"; then
            [ "$current" = 1 ] && continue
            mv -f -- "$SHIP_HOME/$archive" "$SHIP_HOME/$archive.previous"
          else
            rm -f -- "$SHIP_HOME/$archive"
          fi
        fi
      done
      printf '%s\n' "$build" > "$stamp"
      exec "$build/lib/soh.elf" "$rom" "$@"
    '';
  };
}
