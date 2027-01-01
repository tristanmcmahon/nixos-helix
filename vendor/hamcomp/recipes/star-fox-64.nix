# Star Fox 64: Starship (HarbourMasters) exactly as packaged in Helix's pinned Nixpkgs, with one change: when
# hamComp supplies the ROM copy in STARSHIP_ROM, the first-run extraction runs without its four blocking dialogs
# ("provide a ROM?", the zenity file picker, "extraction will begin", "extract another?"). Without STARSHIP_ROM
# every dialog behaves exactly as upstream. No ROM enters the Nix store: the extracted sf64.o2r is written to
# SHIP_HOME (a directory inside hamComp's per-game save directory), and the ROM copy is hamComp's per-launch runtime copy.
# Starship accepts Star Fox 64 US 1.0 (sha1 d8b10885...), the edition the archive holds.
let
  pkgs =
    import
      (builtins.fetchTarball {
        url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
        sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
      })
      {
        system = "x86_64-linux";
        config.allowUnfreePredicate = p: (p.pname or "") == "starship-sf64";
      };
  starship = pkgs.starship-sf64.overrideAttrs (old: {
    # Exact substitutions (--replace-fail): a changed upstream source fails the build instead of silently
    # keeping a dialog.
    postPatch = (old.postPatch or "") + ''
      substituteInPlace src/port/Engine.cpp \
        --replace-fail 'if (ShowYesNoBox("Starship - Asset Extraction"' \
                       'if (std::getenv("STARSHIP_ROM") != nullptr || ShowYesNoBox("Starship - Asset Extraction"' \
        --replace-fail 'if (ShowYesNoBox("Extraction Complete"' \
                       'if (std::getenv("STARSHIP_ROM") == nullptr && ShowYesNoBox("Extraction Complete"' \
        --replace-fail 'ShowMessage(("Starship - Extraction - Found "' \
                       'if (std::getenv("STARSHIP_ROM") == nullptr) ShowMessage(("Starship - Extraction - Found "'
      substituteInPlace src/port/extractor/GameExtractor.cpp \
        --replace-fail 'auto selection = pfd::open_file("Select a file", ".", { "N64 Roms", "*.z64" }).result();' \
                       'const char* hamcompRom = std::getenv("STARSHIP_ROM"); std::vector<std::string> selection = hamcompRom ? std::vector<std::string>{ hamcompRom } : pfd::open_file("Select a file", ".", { "N64 Roms", "*.z64" }).result();'
    '';
  });
in
{
  package = pkgs.writeShellApplication {
    name = "star-fox-64";
    runtimeInputs = [ pkgs.coreutils ];
    text = ''
      rom="''${1:?hamComp passes the ROM copy as the first argument}"
      shift
      # The NAS save share refuses symlinks, so the bundled files are copied (not linked, as nixpkgs' own
      # wrapper does) into the per-game data directory, refreshed only when the build changes.
      dir="$HOME/.local/share/starship-sf64"
      share="${starship}/share/starship-sf64"
      mkdir -p "$dir"
      if [ "$(cat "$dir/.hamcomp-assets" 2>/dev/null)" != "${starship}" ]; then
        chmod -R u+w "$dir/assets" 2>/dev/null || true
        rm -rf -- "$dir/assets"
        rm -f -- "$dir/starship.o2r" "$dir/config.yml" "$dir/gamecontrollerdb.txt"
        cp -r "$share/assets" "$share/starship.o2r" "$share/config.yml" "$share/gamecontrollerdb.txt" "$dir/"
        chmod -R u+w "$dir/assets" "$dir/starship.o2r" "$dir/config.yml" "$dir/gamecontrollerdb.txt"
        printf '%s\n' "${starship}" > "$dir/.hamcomp-assets"
      fi
      # A half-written archive from an interrupted extraction is removed so the next launch extracts again.
      if [ -e "$dir/sf64.o2r" ] && [ ! -s "$dir/sf64.o2r" ]; then rm -f -- "$dir/sf64.o2r"; fi
      export SHIP_HOME="$dir"
      export STARSHIP_ROM="$rom"
      cd "$dir"
      exec "${starship}/bin/.starship-sf64-wrapped" "$@"
    '';
  };
}
