# Cannonball (djyt/cannonball): the enhanced, decompiled OutRun engine. Pinned
# to the latest tagged release, v0.34 (2021-04-26) -- the repository's default
# branch has untagged commits after it, but the maintainer does not maintain
# Linux ports, so the last reviewed, tagged release is the safer pin.
#
# No ROM enters the Nix store or this expression: the real OutRun Revision B
# ROM set lives under hamComp's own "OutRun-Arcade" hash collection (see
# hamcomp/asset_roots.py), supplied by the owner, and is read at runtime via
# the wrapper script below -- never baked into the build.
#
# Build deps (CMake, SDL2, Boost, OpenGL) and the Linux CMake target
# (cmake/linux.cmake) are exactly what upstream's own CMakeLists.txt
# (cmake/CMakeLists.txt) requires; verified by reading both files at the
# pinned revision, not assumed.
let
  pkgs = import (builtins.fetchTarball {
    url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
    sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
  }) { system = "x86_64-linux"; };

  src = pkgs.fetchFromGitHub {
    owner = "djyt";
    repo = "cannonball";
    rev = "0f3fabcb80682c34487eb68cbf91ec6d8884b54d"; # tag v0.34
    hash = "sha256-ND8UZtUU9YlcT/WS2JbrY5kLizGBksgnqKUzo5BehzA=";
  };

  cannonball-unwrapped = pkgs.stdenv.mkDerivation {
    pname = "cannonball-unwrapped";
    version = "0.34";
    inherit src;

    nativeBuildInputs = [ pkgs.cmake ];
    buildInputs = [ pkgs.SDL2 pkgs.boost pkgs.libGL ];

    # cmake/CMakeLists.txt expects to be configured from inside cmake/ (its
    # own source references, e.g. ../src/main and ../res, are relative to
    # that directory), so this points -S at it explicitly rather than
    # relying on the default top-level CMakeLists.txt lookup.
    configurePhase = ''
      runHook preConfigure
      # cmake/CMakeLists.txt declares cmake_minimum_required(VERSION 3.3.2);
      # modern CMake has dropped compatibility below 3.5 entirely (confirmed
      # directly: the build fails on this exact line without the flag below,
      # which is CMake's own suggested fix). Nothing in the pinned CMakeLists
      # actually needs policies older than 3.5 -- it's a plain, unconditional
      # add_executable + find_package build with no legacy policy behavior
      # relied upon.
      # src/main/frontend/menu.hpp uses std::int16_t without including
      # <cstdint> itself; it only ever worked because some other header it
      # pulled in happened to expose it transitively. Confirmed directly:
      # the build fails there first under this modern libstdc++, which no
      # longer does that. Forcing <cstdint> into every translation unit,
      # rather than patching just that one header, since the same 2021-era
      # codebase is likely to have the same gap elsewhere that just hasn't
      # been hit yet.
      cmake -S cmake -B build -DTARGET=linux.cmake -DOPENGL=1 \
        -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
        -DCMAKE_CXX_FLAGS="-include cstdint" \
        -DCMAKE_BUILD_TYPE=Release
      runHook postConfigure
    '';

    buildPhase = ''
      runHook preBuild
      cmake --build build -j"$NIX_BUILD_CORES"
      runHook postBuild
    '';

    # build/res/{tilemap,tilepatch}.bin and res/gamecontrollerdb.txt are
    # upstream's own fixed binary resources (not ROM data -- level tile
    # layout tables and an SDL controller database); build/config.xml is
    # upstream's committed default, copied verbatim by their own
    # CMakeLists.txt. The wrapper below generates its own config.xml per
    # launch instead of using this one, but it ships anyway as the
    # unmodified upstream reference.
    installPhase = ''
      runHook preInstall
      mkdir -p "$out/bin" "$out/res"
      cp build/cannonball "$out/bin/cannonball"
      cp build/res/tilemap.bin build/res/tilepatch.bin build/res/gamecontrollerdb.txt "$out/res/"
      cp build/config.xml "$out/res/config.xml.upstream-default"
      runHook postInstall
    '';
  };
in
{
  # hamComp's manifest entrypoint. Cannonball only accepts a ROM directory
  # and a resource directory through its own config.xml (-cfgfile is the
  # only relevant CLI flag; there is no --basedir-style override), which
  # doesn't fit hamComp's existing {romdir}-as-CLI-arg runtime model used by
  # single-file console ports (verified by reading src/main/main.cpp's
  # parse_command_line and src/main/frontend/config.cpp directly) -- so
  # this wrapper bridges the two: it reads HAMCOMP_ROM_DIR (the manifest's
  # {romdir}, via [runtime].env) and $HOME (hamComp's own per-game save
  # directory, already set for every launch), writes a config.xml into
  # $HOME (never into the immutable, digest-verified install tree) with
  # those paths filled in, and execs the real binary with it. See
  # docs/cannonball-outrun.md for why this exists and what it does NOT yet
  # solve (a reusable mechanism for other titles that need this).
  package = pkgs.writeShellApplication {
    name = "cannonball";
    runtimeInputs = [ ];
    text = ''
      : "''${HAMCOMP_ROM_DIR:?HAMCOMP_ROM_DIR must be set, from the manifest romdir placeholder}"
      : "''${HOME:?HOME must be set, to hamComp per-game save directory}"
      cfg="$HOME/config.xml"
      # Runtime profile values (hamComp [[profile]], owner direction 2026-12-31). Each falls back to the
      # value this wrapper always wrote before profiles existed, so the default experience is unchanged.
      # Only 0/1/2 digits are accepted; anything else falls back to the default.
      pick() { case "''${1-}" in 0|1|2) printf %s "$1" ;; *) printf %s "$2" ;; esac; }   # fps: 0, 1 or 2
      pickb() { case "''${1-}" in 0|1) printf %s "$1" ;; *) printf %s "$2" ;; esac; }    # on/off settings
      fps=$(pick "''${CANNONBALL_FPS-}" 2)
      wide=$(pickb "''${CANNONBALL_WIDESCREEN-}" 1)
      hires=$(pickb "''${CANNONBALL_HIRES-}" 1)
      fixbugs=$(pickb "''${CANNONBALL_FIXBUGS-}" 1)
      counter=$(pickb "''${CANNONBALL_FPS_COUNTER-}" 1)
      # Say what this launch really uses, so a profile is never silently ignored (an older build ignores them).
      echo "cannonball settings: fps=$fps widescreen=$wide hires=$hires fix_bugs=$fixbugs profile=''${HAMCOMP_PROFILE-none}" >&2
      res="${cannonball-unwrapped}/res"
      cat > "$cfg" <<CONFIG
      <?xml version="1.0" encoding="utf-8"?>
      <data>
          <rompath>$HAMCOMP_ROM_DIR/</rompath>
          <respath>$res/</respath>
          <savepath>$HOME/</savepath>
          <crc32>1</crc32>
      </data>
      <video>
          <mode>0</mode>
          <window><scale>2</scale></window>
          <scanlines>0</scanlines>
          <fps>$fps</fps>
          <fps_counter>$counter</fps_counter>
          <widescreen>$wide</widescreen>
          <hires>$hires</hires>
          <filtering>1</filtering>
          <vsync>1</vsync>
          <shadow>0</shadow>
      </video>
      <sound>
          <enable>1</enable>
          <rate>48000</rate>
          <advertise>1</advertise>
          <preview>1</preview>
          <fix_samples>0</fix_samples>
          <music_timer>30</music_timer>
      </sound>
      <controls>
          <gear>0</gear>
          <pad_id>0</pad_id>
          <rumble>1</rumble>
          <keyconfig>
              <up>1073741906</up><down>1073741905</down><left>1073741904</left><right>1073741903</right>
              <acc>122</acc><brake>120</brake><gear1>32</gear1><gear2>32</gear2>
              <start>49</start><coin>53</coin><menu>286</menu><view>304</view>
          </keyconfig>
          <padconfig>
              <acc>-1</acc><brake>-1</brake><gear1>-1</gear1><gear2>-1</gear2>
              <start>-1</start><coin>-1</coin><menu>-1</menu><view>-1</view>
              <up>-1</up><down>-1</down><left>-1</left><right>-1</right>
          </padconfig>
          <steerspeed>3</steerspeed>
          <pedalspeed>4</pedalspeed>
          <analog enabled="1">
              <axis><wheel>-1</wheel><accel invert="0">-1</accel><brake invert="0">-1</brake></axis>
              <wheel><zone>0</zone><dead>16</dead></wheel>
              <haptic enabled="0"><max_force>8500</max_force><min_force>7000</min_force><force_duration>20</force_duration></haptic>
          </analog>
      </controls>
      <engine>
          <time>0</time>
          <traffic>1</traffic>
          <freeplay>1</freeplay>
          <japanese_tracks>0</japanese_tracks>
          <prototype>0</prototype>
          <levelobjects>1</levelobjects>
          <randomgen>1</randomgen>
          <fix_bugs>$fixbugs</fix_bugs>
          <fix_timer>0</fix_timer>
          <new_attract>1</new_attract>
          <offroad>0</offroad>
          <grippy_tyres>0</grippy_tyres>
          <bumper>0</bumper>
          <turbo>0</turbo>
          <car_color>0</car_color>
          <layout_debug>0</layout_debug>
      </engine>
      <scores><delete_last_entry>1</delete_last_entry><hiscore_timer>40</hiscore_timer></scores>
      <time_trial><laps>3</laps><traffic>3</traffic></time_trial>
      <continuous><traffic>3</traffic></continuous>
      <menu><enabled>1</enabled><roadspeed>25</roadspeed></menu>
      CONFIG
      exec "${cannonball-unwrapped}/bin/cannonball" -cfgfile "$cfg" "$@"
    '';
  };
}
