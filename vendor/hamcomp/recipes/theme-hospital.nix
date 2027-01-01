# Theme Hospital through CorsixTH (the maintained open reimplementation), exactly as packaged in Helix's pinned
# Nixpkgs. CorsixTH needs the original game's data folder; hamComp supplies the owner's eXoDOS archive per launch
# (owner decision 7, 2026-12-31: exact named files), SHA-1-verified, in its private runtime folder; this wrapper unpacks
# only the game's HOSPITAL folder beside it, and hamComp removes the whole folder after exit. Nothing proprietary enters the Nix store. The wrapper points CorsixTH's config.txt (in hamComp's
# per-game save tree) at that folder on every launch, keeping every other setting the owner has made.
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
    name = "theme-hospital";
    runtimeInputs = [ pkgs.coreutils pkgs.gawk pkgs.gnugrep pkgs.unzip ];
    text = ''
      zip="''${1:?hamComp passes the verified eXoDOS archive copy as the first argument}"
      shift
      # CorsixTH fills a missing player_name from $USER and fails during setup when $USER is unset (it then never
      # opens its window); hamComp's smoke and play environments do not pass USER through.
      export USER="''${USER:-player}"
      run="$(dirname -- "$zip")"
      # Play: hamComp's private per-launch folder is writable and removed after exit. Smoke: that folder is mounted
      # read-only inside the sandbox, so extract into a private temporary folder that vanishes with the sandbox.
      if [ -w "$run" ]; then dest="$run"; else dest="$(mktemp -d)"; fi
      data="$dest/ThemHosp/HOSPITAL"
      if [ ! -f "$data/DATA/VBLK-0.TAB" ]; then
        unzip -q -o "$zip" 'ThemHosp/HOSPITAL/*' -d "$dest"   # the archive's SHA-1 is pinned: no '..' or link members
      fi
      [ -f "$data/DATA/VBLK-0.TAB" ] || { echo "theme-hospital: the archive has no Theme Hospital data" >&2; exit 1; }
      cfgdir="''${XDG_CONFIG_HOME:-$HOME/.config}/CorsixTH"
      cfg="$cfgdir/config.txt"
      mkdir -p "$cfgdir"
      if [ -f "$cfg" ] && grep -q '^theme_hospital_install' "$cfg"; then
        tmp="$(mktemp "$cfgdir/config.XXXXXX")"   # unique: two launches never share a temporary file
        awk -v d="$data" '/^theme_hospital_install/ { print "theme_hospital_install = [[" d "]]"; next } { print }' "$cfg" > "$tmp"
        mv -f -- "$tmp" "$cfg"
      else
        # CorsixTH fills every setting not in the file with its own defaults.
        printf 'theme_hospital_install = [[%s]]\n' "$data" >> "$cfg"
      fi
      # A pinned build never phones home for updates (set once; the owner may change it later).
      grep -q '^check_for_updates' "$cfg" || printf 'check_for_updates = false\n' >> "$cfg"
      exec ${pkgs.corsix-th}/bin/corsix-th "$@"
    '';
  };
}
