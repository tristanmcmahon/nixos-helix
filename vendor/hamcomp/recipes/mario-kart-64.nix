# Mario Kart 64 through SpaghettiKart 1.0.0 (HarbourMasters) exactly as packaged in
# Helix's pinned Nixpkgs. Nixpkgs licenses it unfree ("reverse engineering"), so only
# this one package is allowed. No ROM enters the Nix store.
#
# The entrypoint is a launcher that replaces Nixpkgs' bin/Spaghettify wrapper: that
# wrapper SYMLINKS the packaged assets into $HOME/.local/share/spaghettikart, and the
# NAS save share (hamComp's HOME) refuses symlinks. The launcher prepares the same
# directory with COPIES instead (about 11 MB, once per build, recorded in a stamp),
# pins XDG_DATA_HOME so the game's own data directory is that same one, and runs the
# unwrapped binary from there, with zenity on PATH as the wrapper had.
#
# SpaghettiKart builds mk64.o2r on its first run (after one "generate?" question)
# from a .z64 with a known hash in its working directory. Only while there is no
# usable mk64.o2r (it must open as a zip; an unreadable one is removed) does the
# launcher copy hamComp's ROM there as baserom.us.z64. It then runs the game as a
# child and deletes that copy when the game exits (on a signal too); otherwise it
# just execs the game.
let
  pkgs =
    import
      (builtins.fetchTarball {
        url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
        sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
      })
      {
        system = "x86_64-linux";
        config.allowUnfreePredicate = p: (p.pname or "") == "spaghettikart";
      };
  kart = pkgs.spaghettikart;
in
{
  package = pkgs.writeShellApplication {
    name = "mario-kart-64";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.unzip
    ];
    text = ''
      rom="''${1:?hamComp passes the ROM copy as the first argument}"
      shift
      export XDG_DATA_HOME="$HOME/.local/share"
      dir="$XDG_DATA_HOME/spaghettikart"
      share="${kart}/share/spaghettikart"
      mkdir -p "$dir"
      if [ "$(cat "$dir/.hamcomp-assets" 2>/dev/null)" != "${kart}" ]; then
        chmod -R u+w "$dir/yamls" "$dir/meta" 2>/dev/null || true   # store copies are read-only, even half-done
        rm -rf -- "$dir/yamls" "$dir/meta"
        rm -f -- "$dir/spaghetti.o2r" "$dir/config.yml" "$dir/gamecontrollerdb.txt"   # read-only after a half-done copy
        cp -r "$share/yamls" "$share/meta" "$share/spaghetti.o2r" "$share/config.yml" "$share/gamecontrollerdb.txt" "$dir/"
        chmod -R u+w "$dir/yamls" "$dir/meta" "$dir/spaghetti.o2r" "$dir/config.yml" "$dir/gamecontrollerdb.txt"
        printf '%s\n' "${kart}" > "$dir/.hamcomp-assets"
      fi
      rm -f -- "$dir/baserom.us.z64"
      export PATH="${pkgs.zenity}/bin:$PATH"
      cd "$dir"
      usable() { [ -s mk64.o2r ] && unzip -qql mk64.o2r >/dev/null 2>&1; }
      if usable && [ "$(cat .hamcomp-archive 2>/dev/null)" = "${kart}" ]; then
        exec "${kart}/bin/.Spaghettify-wrapped" "$@"
      fi
      # No usable mk64.o2r for THIS build: an unreadable one is removed, one made by another
      # build moved aside (.previous); the ROM copy is supplied for the game to regenerate it,
      # and the archive is stamped only once the game has exited leaving a usable one.
      if [ -e mk64.o2r ]; then
        if usable; then mv -f -- mk64.o2r mk64.o2r.previous; else rm -f -- mk64.o2r; fi
      fi
      # The game runs as a child so the ROM copy can be removed after it exits. A signal is
      # forwarded and the game waited for, killed after 10 s if it ignores it (never left
      # running without its launcher); the archive is stamped once the game has exited.
      pid=""
      rc=0
      # shellcheck disable=SC2329 # invoked by trap
      finish() {
        if usable; then printf '%s\n' "${kart}" > "$dir/.hamcomp-archive"; fi
        rm -f -- "$dir/baserom.us.z64"
      }
      # shellcheck disable=SC2329 # invoked by trap
      stop() {
        if [ -n "$pid" ]; then
          # SpaghettiKart can ignore SIGTERM (a modal dialog never handles the quit event), and
          # hamComp waits for this launcher however long it takes: escalate after 10 s.
          kill -TERM "$pid" 2>/dev/null || true
          for _ in 1 2 3 4 5 6 7 8 9 10; do
            kill -0 "$pid" 2>/dev/null || break
            sleep 1
          done
          kill -KILL "$pid" 2>/dev/null || true
          wait "$pid" || true
        fi
        finish
        exit 143
      }
      trap finish EXIT
      trap stop TERM INT HUP
      cp -- "$rom" baserom.us.z64
      "${kart}/bin/.Spaghettify-wrapped" "$@" &
      pid=$!
      wait "$pid" || rc=$?
      exit "$rc"
    '';
  };
}
