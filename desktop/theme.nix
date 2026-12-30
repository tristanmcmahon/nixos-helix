{ lib, pkgs, ... }:

let
  palettes = import ../config/theme/palettes.nix;
  themes = palettes.order;
  randomThemes = builtins.filter (theme: palettes.themes.${theme}.random) themes;
  themePattern = builtins.concatStringsSep "|" themes;
  schemeName =
    theme: "HelixGraphite" + lib.replaceStrings [ " " ] [ "" ] palettes.themes.${theme}.name;
  themeFamily = import ../packages/helix-theme-family.nix { inherit pkgs; };
  greeterPresentation = import ../packages/helix-greeter-presentation.nix {
    inherit pkgs themeFamily;
  };
  helixK70 = pkgs.writeShellScriptBin "helix-k70" ''
    exec ${pkgs.python3}/bin/python3 ${../scripts/helix_k70.py} "$@"
  '';
  helixTheme = pkgs.writeShellApplication {
    name = "helix-theme";
    runtimeInputs = with pkgs; [
      coreutils
      dconf
      glib
      kdePackages.baloo
      kdePackages.kconfig
      kdePackages.plasma-workspace
      procps
      python3
      systemd
      util-linux
    ];
    text = ''
      export XDG_CONFIG_HOME="''${XDG_CONFIG_HOME:-$HOME/.config}"
      state_dir="''${XDG_STATE_HOME:-$HOME/.local/state}/helix"
      selection_file="$state_dir/theme"

      describe() {
        ${builtins.concatStringsSep "
        " (
          map (
            theme: "printf '%-10s %s\\n' ${theme} ${lib.escapeShellArg palettes.themes.${theme}.description}"
          ) themes
        )}
      }
      authority() {
        python3 /etc/helix/theme/appearance-authority.py \
          --config "$XDG_CONFIG_HOME" --state "$state_dir" "$@"
      }
      case ''${1:-} in
      status) authority status; exit 0 ;;
      --check) authority check; exit $? ;;
      esac

      # Serialize selection (including random) and all managed writes.
      case ''${1:-} in
      random|reapply|${themePattern})
        mkdir -p "$state_dir"
        exec 9>"$state_dir/theme.lock"
        flock -x 9
        ;;
      esac
      selected=fern
      [[ -r $selection_file ]] && read -r selected < "$selection_file"
      case $selected in ${themePattern}) ;; *) selected=fern ;; esac

      case ''${1:-} in
      list) describe; exit 0 ;;
      current) printf '%s\n' "$selected"; exit 0 ;;
      reapply) ;;
      ${themePattern}) selected=$1 ;;
      random)
        pool=(${builtins.concatStringsSep " " randomThemes})
        eligible=()
        for candidate in "''${pool[@]}"; do
          [[ $candidate == "$selected" ]] || eligible+=("$candidate")
        done
        index=$((RANDOM % ''${#eligible[@]}))
        selected="''${eligible[$index]}"
        ;;
      --help|-h|"") printf 'Usage: helix-theme {list|current|random|${themePattern}|status|--check|reapply}\n'; exit 0 ;;
      *) printf 'Unknown Helix theme: %s\n' "$1" >&2; exit 2 ;;
      esac

      source=/etc/helix/themes/$selected
      [[ -d $source ]] || { printf 'Theme assets unavailable: %s\n' "$source" >&2; exit 1; }
      mkdir -p "$state_dir" "$XDG_CONFIG_HOME/helix/theme" "$XDG_CONFIG_HOME/ghostty" \
        "$XDG_CONFIG_HOME/AdwSteamGtk"
      preference=$(authority preference "$selected")
      authority begin "$selected"
      trap 'printf "Theme application interrupted; run helix-theme reapply to repair.\n" >&2' ERR
      authority copy "$source/steam.css" "$XDG_CONFIG_HOME/AdwSteamGtk/custom.css"
      # ghostty-profile owns the Ghostty profile. Main follows the Helix theme;
      # an explicit Moss, Slate or Ember choice must survive theme changes.
      ghostty_choice=main
      [[ -r $XDG_CONFIG_HOME/ghostty/profile-name ]] && read -r ghostty_choice < "$XDG_CONFIG_HOME/ghostty/profile-name"
      if [[ $ghostty_choice == main ]]; then
        authority copy "$source/ghostty.ghostty" "$XDG_CONFIG_HOME/ghostty/profile.ghostty"
      fi
      python3 /etc/helix/theme/apply-theme-settings.py merge-ini \
        "$source/gtk-3.0-settings.ini" "$XDG_CONFIG_HOME/gtk-3.0/settings.ini"
      python3 /etc/helix/theme/apply-theme-settings.py merge-ini \
        "$source/gtk-4.0-settings.ini" "$XDG_CONFIG_HOME/gtk-4.0/settings.ini"
      python3 /etc/helix/theme/apply-theme-settings.py merge-zed \
        "$source/zed.json" "$XDG_CONFIG_HOME/zed/settings.json"

      if [[ -n ''${DBUS_SESSION_BUS_ADDRESS:-} && -n ''${XDG_CURRENT_DESKTOP:-} ]]; then
        # Best-effort live-apply for already-running GTK apps/portals; the
        # GTK settings.ini merge above is the real mechanism and does not
        # depend on this. A host without gsettings-desktop-schemas on its
        # XDG_DATA_DIRS has no org.gnome.desktop.interface schema to set, and
        # must not abort the KDE block below under set -e for that reason.
        gsettings set org.gnome.desktop.interface color-scheme "$preference" 2>/dev/null || true
        gsettings set org.gnome.desktop.interface gtk-theme Breeze-Dark 2>/dev/null || true
        gsettings set org.gnome.desktop.interface icon-theme breeze-dark 2>/dev/null || true
        if gsettings writable io.github.Foldex.AdwSteamGtk prefs-install-custom-css >/dev/null 2>&1; then
          gsettings set io.github.Foldex.AdwSteamGtk prefs-install-custom-css true
        fi
        if [[ $XDG_CURRENT_DESKTOP == *KDE* ]]; then
          case $selected in
            ${builtins.concatStringsSep "\n            " (
              map (theme: "${theme}) scheme=${schemeName theme} ;;") themes
            )}
          esac
          # A missing style must not take the rest of this KDE block down with it (set -e).
          plasma-apply-desktoptheme helix || plasma-apply-desktoptheme breeze-dark
          kwriteconfig6 --file kdeglobals --group KDE --key widgetStyle Breeze
          kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key library org.kde.breeze
          kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key theme Breeze
          kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key BorderSize Tiny
          kwriteconfig6 --file breezerc --group Common --key OutlineIntensity 35
          kwriteconfig6 --file breezerc --group Common --key ShadowStrength 180
          plasma-apply-colorscheme "$scheme"
          plasma-apply-wallpaperimage "$source/wallpaper.svg"
          # The screen locker is a separate surface from the desktop and SDDM.
          # Use upstream Plasma settings; do not change authentication or locking policy.
          kwriteconfig6 --file kscreenlockerrc --group Greeter --key WallpaperPlugin org.kde.image
          kwriteconfig6 --file kscreenlockerrc --group Greeter --group Wallpaper --group org.kde.image --group General --key Image "file://$source/lockscreen.svg"
          kwriteconfig6 --file kscreenlockerrc --group Greeter --group Wallpaper --group org.kde.image --group General --key PreviewImage "file://$source/lockscreen.svg"
          kwriteconfig6 --file kscreenlockerrc --group Greeter --group LnF --group General --key alwaysShowClock --type bool false
          kwriteconfig6 --file kscreenlockerrc --group Greeter --group LnF --group General --key hideClockWhenIdle --type bool true
          kwriteconfig6 --file kscreenlockerrc --group Greeter --group LnF --group General --key showMediaControls --type bool false
          kwriteconfig6 --file konsolerc --group "Desktop Entry" --key DefaultProfile "$scheme.profile"
          # Performance: no compositor eye-candy, no splash, no tearing
          # penalty for fullscreen games, and no background file indexing on
          # a workstation whose libraries (ROMs, game installs) Baloo would
          # otherwise crawl. Re-enable per-key in System Settings if wanted.
          kwriteconfig6 --file kdeglobals --group KDE --key AnimationDurationFactor 0
          kwriteconfig6 --file ksplashrc --group KSplash --key Theme None
          kwriteconfig6 --file kwinrc --group Plugins --key blurEnabled false
          # Hidden panels need no glowing approach hint. Persist the native
          # setting and unload the effect live; reconfigure alone did not.
          kwriteconfig6 --file kwinrc --group Plugins --key screenedgeEnabled --type bool false
          if ! busctl --user call org.kde.KWin /Effects org.kde.kwin.Effects unloadEffect s screenedge >/dev/null 2>&1; then
            printf 'KWin screen-edge live unload unavailable; persisted disabled setting.\n' >&2
          fi
          kwriteconfig6 --file kwinrc --group Compositing --key AllowTearing true
          balooctl6 disable 2>/dev/null || true
        fi
        systemctl --user reload app-com.mitchellh.ghostty.service 2>/dev/null || pkill -USR2 -x ghostty 2>/dev/null || true
      fi
      authority publish "$selected"
      trap - ERR
      ${helixK70}/bin/helix-k70 || true
      printf 'Applied Helix Graphite + %s. Run helix-theme --check to verify; restart Steam for its custom CSS to take effect.\n' "$selected"
    '';
  };
  applyTheme = pkgs.writeShellApplication {
    name = "helix-apply-theme";
    runtimeInputs = [ helixTheme ];
    text = ''
      case ''${1:-} in
      ""|--force) exec helix-theme fern ;;
      --help|-h) printf 'Usage: helix-apply-theme [--force|--help]\n' ;;
      *) printf 'Usage: helix-apply-theme [--force|--help]\n' >&2; exit 2 ;;
      esac
    '';
  };
  applySteamTheme = pkgs.writeShellApplication {
    name = "helix-apply-steam-theme";
    runtimeInputs = [
      pkgs.adwsteamgtk
      pkgs.coreutils
      pkgs.glib
      pkgs.procps
    ];
    text = ''
      if [[ ''${1:-} == --help ]]; then
        printf 'Usage: helix-apply-steam-theme\nClose Steam first; the current Helix palette will be installed.\n'
        exit 0
      fi
      [[ $# -eq 0 ]] || { printf 'Usage: helix-apply-steam-theme\n' >&2; exit 2; }
      if pgrep -x steam >/dev/null || pgrep -x steamwebhelper >/dev/null; then
        printf 'Close Steam completely before applying its theme.\n' >&2
        exit 1
      fi
      current="''${XDG_CONFIG_HOME:-$HOME/.config}/helix/theme/current/steam.css"
      [[ -r $current ]] || current=/etc/helix/theme/steam.css
      install -Dm644 "$current" "''${XDG_CONFIG_HOME:-$HOME/.config}/AdwSteamGtk/custom.css"
      if gsettings writable io.github.Foldex.AdwSteamGtk prefs-install-custom-css >/dev/null 2>&1; then
        gsettings set io.github.Foldex.AdwSteamGtk prefs-install-custom-css true
      else
        printf 'AdwSteamGtk settings schema is unavailable; continuing with CSS installation.\n' >&2
      fi
      adwaita-steam-gtk --install --options \
        'color_theme:oled;rounded_corners:false;win_controls:windows;win_controls_layout:auto'
      printf 'Applied the current Helix Steam skin. Start Steam to inspect it.\n'
    '';
  };
  # The Helix Plasma Style. It deliberately ships NO `colors` file: Breeze Dark's fixed colours (a blue-grey window
  # background) override the active Helix colour scheme on every Plasma surface, so panels, popups and tooltips stopped
  # following the palette. Without one, every surface takes the scheme's colours. It overrides only the task-button
  # artwork (quieter chrome); everything else falls back to Plasma's default style.
  plasmaStyle = pkgs.runCommand "helix-plasma-style" { } ''
    mkdir -p "$out/share/plasma/desktoptheme"
    cp -r ${../config/plasma/desktoptheme/helix} "$out/share/plasma/desktoptheme/helix"
  '';
in
{
  programs.dconf.enable = true;
  services.displayManager.sddm.theme = "helix-graphite-fern";
  environment = {
    # KPackage must discover a real package directory, not the merged profile
    # directory whose individual symlinks fail its path-containment checks.
    sessionVariables.XDG_DATA_DIRS = lib.mkBefore [
      "${greeterPresentation}/share"
      "${plasmaStyle}/share"
    ];
    systemPackages = [
      themeFamily
      pkgs.kdePackages.breeze-gtk
      pkgs.kdePackages.breeze-icons
      pkgs.kdePackages.kconfig
      helixTheme
      helixK70
      plasmaStyle
      applyTheme
      applySteamTheme
      (lib.hiPrio greeterPresentation)
    ];
    etc =
      builtins.listToAttrs (
        map (theme: {
          name = "helix/themes/${theme}";
          value.source = "${themeFamily}/generated/${theme}";
        }) themes
      )
      // {
        "helix/theme/gtk-3.0-settings.ini".source = ../config/theme/gtk-3.0-settings.ini;
        "helix/theme/gtk-4.0-settings.ini".source = ../config/theme/gtk-4.0-settings.ini;
        "helix/theme/fuzzel.ini".source = "${themeFamily}/generated/fern/fuzzel.ini";
        "helix/theme/steam.css".source = "${themeFamily}/generated/fern/steam.css";
        "helix/theme/wallpaper.svg".source = "${themeFamily}/generated/fern/wallpaper.svg";
        "helix/theme/apply-theme-settings.py".source = ../scripts/apply-theme-settings.py;
        "helix/theme/appearance-authority.py".source = ../scripts/appearance-authority.py;
        "xdg/autostart/helix-theme.desktop".text = ''
          [Desktop Entry]
          Type=Application
          Name=Helix Theme
          Comment=Choose a new civilized Helix theme after Plasma starts
          Exec=${helixTheme}/bin/helix-theme random
          OnlyShowIn=KDE;
          NoDisplay=true
        '';
      };
  };

}
