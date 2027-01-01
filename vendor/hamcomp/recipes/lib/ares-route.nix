# The emulator route, thinly: one accurate multi-system emulator (ares) behind a hamComp launcher, for the vanilla
# edition of a work (the official release, unmodified, run as the hardware ran it). Chosen on the evidence in
# docs/vanilla-emulation-route.md. A recipe for another title or system calls this with its own name and system;
# nothing here knows a particular game, and no ROM ever enters the Nix store (hamComp copies it in per launch and
# removes it after).
#
# Isolation: hamComp gives each edition its own HOME (its save directory), so ares's settings, saves and
# screenshots for this edition live there and nowhere else. Saves never sit beside the per-launch ROM copy.
#
# Vanilla settings: no run-ahead, no rewind, no fast boot, no Expansion Pak for titles that never used one,
# original 4:3 aspect with overscan. Presentation stays the hardware's; only the controller is mapped.
{ pkgs, name, system, expansionPak ? false }:
let
  ares = pkgs.ares;
  padBindings = pkgs.stdenv.mkDerivation {
    pname = "ares-pad-bindings";
    version = "1";
    src = ./ares-pad-bindings.c;
    dontUnpack = true;
    nativeBuildInputs = [ pkgs.pkg-config ];
    buildInputs = [ pkgs.sdl3 ];
    buildPhase = ''$CC -O2 -Wall -Wextra -Werror -o ares-pad-bindings $src $(pkg-config --cflags --libs sdl3)'';
    installPhase = ''install -Dm755 ares-pad-bindings $out/bin/ares-pad-bindings'';
  };
  lavapipe = "${pkgs.mesa}/share/vulkan/icd.d/lvp_icd.x86_64.json";
in
pkgs.writeShellApplication {
  inherit name;
  runtimeInputs = [ pkgs.coreutils pkgs.gawk pkgs.getent ];
  text = ''
    rom="''${1:?hamComp passes the ROM copy as the first argument}"
    shift
    conf="$HOME/ares"
    mkdir -p "$conf/saves" "$conf/screenshots"
    settings="$conf/settings.bml"
    if [ ! -s "$settings" ]; then
      cat > "$settings" <<SETTINGS
    Video
      Driver: OpenGL 3.2
      AspectCorrectionMode: Standard
      Overscan: true
      ColorEmulation: true
    Audio
      Driver: SDL
    Input
      Driver: SDL
      Defocus: Pause
    Boot
      Fast: false
      Prefer: NTSC-U
    General
      ShowStatusBar: false
      Rewind: false
      RunAhead: false
      AutoSaveMemory: true
      NoFilePrompt: true
    Paths
      Saves: $conf/saves/
      Screenshots: $conf/screenshots/
    Nintendo64
      ExpansionPak: ${if expansionPak then "true" else "false"}
    SETTINGS
    fi
    # Every launch re-applies what makes this edition vanilla and isolated (paths under this HOME, no run-ahead, rewind
    # or fast boot, the Expansion Pak setting), so a moved HOME or a changed route default reaches existing settings.
    # "=Section/Key: value" replaces a value; "~Section/Key: value" replaces only a binding's first slot and keeps the
    # owner's other slots (keyboard bindings). Keys this launch says nothing about are left exactly as they are.
    overrides="$(printf '%s\n' \
      "=Paths/Saves: $conf/saves/" "=Paths/Screenshots: $conf/screenshots/" \
      "=General/RunAhead: false" "=General/Rewind: false" "=Boot/Fast: false" \
      "=Nintendo64/ExpansionPak: ${if expansionPak then "true" else "false"}")"
    # Map the connected controller through SDL's gamepad database (DualSense, DualSense Edge, USB or Bluetooth).
    # No controller: the bindings already saved stay as they are.
    if map="$(${padBindings}/bin/ares-pad-bindings 2>/dev/null)"; then
      overrides="$overrides
    $(printf '%s\n' "$map" | awk -F ': ' '/^#/ { next } $1 ~ /^@/ { print "~Hotkey/" substr($1, 2) ": " $2; next } { print "~VirtualPad1/" $1 ": " $2 }')"
    fi
    printf '%s\n' "$overrides" | awk -v settings="$settings" '
      function flush(sec,   k) {
        for (k in val) if (!(k in done) && index(k, sec "/") == 1) { print "  " substr(k, length(sec) + 2) ": " val[k] > out; done[k] = 1 }
      }
      {
        sub(/^ +/, ""); if ($0 == "") next
        mode = substr($0, 1, 1); rest = substr($0, 2); i = index(rest, ": ")
        if (i == 0) next
        k = substr(rest, 1, i - 1); val[k] = substr(rest, i + 2); slot[k] = (mode == "~")
      }
      END {
        out = settings ".new"; section = ""
        while ((getline line < settings) > 0) {
          if (line ~ /^[^ ]/) { if (section != "") flush(section); section = line; seen[line] = 1; print line > out; continue }
          if (line ~ /^  [^ ]/ && (j = index(line, ": ")) > 0) {
            k = section "/" substr(line, 3, j - 3)
            if ((k in val) && !(k in done)) {
              v = val[k]
              if (slot[k]) {  # keep the existing second and third slots
                n = split(substr(line, j + 2), old, ";"); split(v, nw, ";")
                v = nw[1] ";" (n >= 2 ? old[2] : "") ";" (n >= 3 ? old[3] : "")
              }
              print "  " substr(line, 3, j - 3) ": " v > out; done[k] = 1; continue
            }
          }
          print line > out
        }
        if (section != "") flush(section)
        for (k in val) if (!(k in done)) { s = substr(k, 1, index(k, "/") - 1); if (!(s in seen)) { print s > out; seen[s] = 1; flush(s) } }
        close(out)
      }'
    mv -f "$settings.new" "$settings"
    # The headless smoke forces software GL and has no GPU Vulkan driver: give ares Mesa's software Vulkan there.
    # A real launch on Helix never takes this branch.
    if [ "''${LIBGL_ALWAYS_SOFTWARE:-}" = 1 ] && [ -z "''${VK_ICD_FILENAMES:-}" ]; then
      export VK_ICD_FILENAMES="${lavapipe}"
    fi
    # ares reads the home directory from the password database (nall Path::user); a sandbox without one (the
    # headless smoke) would crash it, so give it a one-line database there. A real launch never takes this branch.
    if ! getent passwd "$(id -u)" >/dev/null 2>&1; then
      printf 'hamcomp:x:%s:%s::%s:/bin/false\n' "$(id -u)" "$(id -g)" "$HOME" > "$conf/.passwd"
      printf 'hamcomp:x:%s:\n' "$(id -g)" > "$conf/.group"
      export LD_PRELOAD="${pkgs.nss_wrapper}/lib/libnss_wrapper.so" NSS_WRAPPER_PASSWD="$conf/.passwd" NSS_WRAPPER_GROUP="$conf/.group"
    fi
    exec ${ares}/bin/ares --system "${system}" --settings-file "$settings" --no-file-prompt --fullscreen "$rom" "$@"
  '';
}
