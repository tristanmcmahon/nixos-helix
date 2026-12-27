# The Legend of Zelda: A Link to the Past through snesrev/zelda3 (MIT), a C
# reimplementation built from source against Helix's pinned Nixpkgs. Not packaged in
# Nixpkgs. No ROM enters the Nix store: only the binary target is built ("zelda3"),
# never zelda3_assets.dat, which upstream derives from the ROM.
#
# The entrypoint is a launcher. The game reads zelda3_assets.dat (and zelda3.ini) from
# its working directory and writes saves under it; the launcher uses
# $HOME/.local/share/zelda3 (under hamComp, HOME is the game's NAS save directory).
# On the first run, while no zelda3_assets.dat exists, it copies upstream's asset
# tools (assets/ and the other/ files they read) to a private temporary directory
# (restool.py changes into its own directory and writes there, so it cannot run from
# the store), extracts the assets from the
# ROM copy hamComp supplies as the first argument, and keeps only zelda3_assets.dat.
# After that the ROM is not needed again.
let
  pkgs =
    import
      (builtins.fetchTarball {
        url = "https://releases.nixos.org/nixos/26.11/nixos-26.11.743.3fa8acbc070d/nixexprs.tar.xz";
        sha256 = "0a70hs5rk1fgarb2b0clw629i49jmrs8j36nznf7dyd31ryk00ha";
      })
      { system = "x86_64-linux"; };

  src = pkgs.fetchFromGitHub {
    owner = "snesrev";
    repo = "zelda3";
    rev = "45a149d8b4bb8098f53d1009f76e76e7d8b79bbf";
    sha256 = "047692lvf1x9fl731m27wxvik4z2s5hrnbw4dx6h0g68s7dnh3vz";
  };

  zelda3 = pkgs.stdenv.mkDerivation {
    pname = "zelda3";
    version = "0-unstable-2026-10-02";
    inherit src;
    nativeBuildInputs = [ pkgs.SDL2 ];
    buildInputs = [ pkgs.SDL2 ];
    # Upstream adds -Werror only when CFLAGS is unset; a newer compiler's new warnings
    # must not fail an otherwise unchanged build.
    env.CFLAGS = "-O2";
    buildFlags = [ "zelda3" ];
    enableParallelBuilding = true;
    installPhase = ''
      runHook preInstall
      install -Dm755 zelda3 $out/bin/zelda3
      mkdir -p $out/share/zelda3
      cp -r assets other $out/share/zelda3/
      install -Dm644 zelda3.ini $out/share/zelda3/zelda3.ini
      install -Dm644 LICENSE.txt $out/share/licenses/zelda3/LICENSE.txt
      runHook postInstall
    '';
  };

  python = pkgs.python3.withPackages (ps: [
    ps.pillow
    ps.pyyaml
  ]);
in
{
  package = pkgs.writeShellApplication {
    name = "a-link-to-the-past";
    runtimeInputs = [ pkgs.coreutils ];
    text = ''
      rom="''${1:?hamComp passes the ROM copy as the first argument}"
      shift
      dir="$HOME/.local/share/zelda3"
      mkdir -p "$dir"
      # Regenerate when the assets are missing or were made by another build (zelda3 refuses
      # an assets file from a different source revision); the file is only ever replaced
      # whole (written as .new, then renamed), so it is never half-written.
      if [ ! -s "$dir/zelda3_assets.dat" ] || [ "$(cat "$dir/.hamcomp-assets" 2>/dev/null)" != "${zelda3}" ]; then
        work="$(mktemp -d)"
        pid=""
        trap 'chmod -R u+w "$work" 2>/dev/null; rm -rf -- "$work"' EXIT
        # A stop during extraction stops restool too, and the EXIT trap removes the work tree.
        trap '[ -z "$pid" ] || kill -TERM "$pid" 2>/dev/null; exit 143' TERM INT HUP
        cp -r ${zelda3}/share/zelda3/assets ${zelda3}/share/zelda3/other "$work/"
        chmod -R u+w "$work"
        ${python}/bin/python3 "$work/assets/restool.py" --extract-from-rom -r "$rom" &
        pid=$!
        wait "$pid"
        pid=""
        trap - TERM INT HUP
        mv "$work/zelda3_assets.dat" "$dir/zelda3_assets.dat.new"
        mv "$dir/zelda3_assets.dat.new" "$dir/zelda3_assets.dat"
        printf '%s\n' "${zelda3}" > "$dir/.hamcomp-assets"
        rm -rf -- "$work"
        trap - EXIT
      fi
      if [ ! -e "$dir/zelda3.ini" ]; then
        cp ${zelda3}/share/zelda3/zelda3.ini "$dir/zelda3.ini"
        chmod u+w "$dir/zelda3.ini"
      fi
      cd "$dir"
      exec ${zelda3}/bin/zelda3 "$@"
    '';
  };
}
