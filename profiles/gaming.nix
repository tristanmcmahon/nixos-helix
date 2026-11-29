{
  config,
  lib,
  pkgs,
  utils,
  ...
}:

let
  helix = import ../config/helix.nix;
  helixLib = import ../lib/helix.nix { inherit lib pkgs utils; };
  cfg = config.helix.gaming;
  doomRoot = "${helix.gamesNvme.mountPoint}/doom";
  # Experimental identity probe. Steam passes the entire launch command as
  # a single argument for Noita (observed on Helix); interpret it as shell
  # command text, not a shell script filename. Other shapes pass through.
  # Neither path wraps /bin/sh in MangoHud or alters loader variables.
  steamLaunchProbe = pkgs.writeShellScript "helix-steam-launch-probe" ''
    app_id="''${SteamAppId:-unknown}"
    compat_id="''${STEAM_COMPAT_APP_ID:-unknown}"
    state_dir="''${XDG_STATE_HOME:-$HOME/.local/state}/helix"
    if [ "$#" -eq 1 ]; then
      mode="command-string"
    else
      mode="argv"
    fi
    if mkdir -p -- "$state_dir" 2>/dev/null; then
      printf 'appid=%s compat_id=%s argc=%s mode=%s\n' \
        "$app_id" "$compat_id" "$#" "$mode" \
        >> "$state_dir/steam-launch-probe.log" 2>/dev/null || true
    fi
    if [ "$#" -eq 1 ]; then
      # Experimental: match only Noita's verified AppID. The manual Steam
      # option "mangohud %command%" successfully captured Noita, but this
      # wrapper position is *not* yet qualified across pressure-vessel.
      if [ "$app_id" = 881100 ]; then
        exec ${pkgs.mangohud}/bin/mangohud /bin/sh -c "$1"
      fi
      exec /bin/sh -c "$1"
    else
      exec /bin/sh "$@"
    fi
  '';
  doomRunnerCommand = pkgs.writeShellApplication {
    name = "doomrunner";
    runtimeInputs = with pkgs; [
      coreutils
      doomrunner
      jq
    ];
    text = ''
      options="''${XDG_DATA_HOME:-"$HOME/.local/share"}/DoomRunner/options.json"
      if [[ -f $options ]] && jq -e 'type == "object"' "$options" >/dev/null 2>&1; then
        options_tmp=$(mktemp "$options.XXXXXX")
        if jq '
          (.engines.engine_list // [] |
            map(select(
              .id == "8b9019b0-6141-4e08-a5dd-helixgzdoom" or
              .path == "/run/current-system/sw/bin/gzdoom"
            ) | .id)
          ) as $gzdoom_ids |
          .presets = ((.presets // []) | map(
            if (.selected_engine as $engine | ($gzdoom_ids | index($engine)) != null)
            then .additional_args = (
              (.additional_args // "") |
              if test("(^|[[:space:]])\\+vid_preferbackend([[:space:]]+|=)[0-9]+")
              then gsub("\\+vid_preferbackend([[:space:]]+|=)[0-9]+"; "+vid_preferbackend 1")
              else . + (if length == 0 then "" else " " end) + "+vid_preferbackend 1"
              end
            )
            else .
            end
          ))
        ' "$options" > "$options_tmp"; then
          chmod --reference="$options" "$options_tmp"
          mv "$options_tmp" "$options"
        else
          rm -f "$options_tmp"
        fi
      fi
      exec DoomRunner "$@"
    '';
  };

  doomSetup = pkgs.writeShellApplication {
    name = "helix-doom-setup";
    runtimeInputs = with pkgs; [
      coreutils
      curl
      findutils
      gnused
      jq
      procps
      unzip
      util-linux
    ];
    text = builtins.readFile ../scripts/helix-doom-setup.sh;
  };
  gameBenchmarkHistory = pkgs.writeShellApplication {
    name = "helix-game-benchmarks";
    runtimeInputs = [ pkgs.python3 ];
    text = ''
      exec python3 ${../scripts/helix-game-benchmarks.py} "$@"
    '';
  };
  # The SSD list comes from config/helix.nix so the script never repeats it.
  falloutLondonSetup = pkgs.writeShellApplication {
    name = "helix-fallout-london-setup";
    runtimeInputs = with pkgs; [
      coreutils
      jq
      procps
      util-linux
    ];
    text = ''
      export HELIX_SSD_ROOTS=${
        lib.escapeShellArg (lib.concatMapStringsSep " " (ssd: "${ssd.id}=${ssd.mountPoint}") helix.ssds)
      }
    ''
    + builtins.readFile ../scripts/helix-fallout-london-setup.sh;
  };
in
{
  options.helix.gaming.enable = lib.mkEnableOption "Steam, Proton tooling and Doom";

  config = lib.mkIf cfg.enable {
    # Steam's NixOS integration installs the client and its controller udev rules.
    programs = {
      steam = {
        enable = true;
        # Steam-scoped MangoHud Vulkan activation: don't change the global
        # desktop environment or edit Steam's mutable launch preferences.
        package = pkgs.steam.override {
          extraEnv = {
            # OBSERVATION ONLY: intentionally experimental. Do not promote this
            # into main before the real Steam launch path is qualified.
            STEAM_GAME_LAUNCH_SHELL = "${steamLaunchProbe}";
            MANGOHUD = "1";
            MANGOHUD_CONFIG = "autostart_log=5,log_duration=0,log_interval=100,output_folder=${helix.home}/.local/state/helix/game-benchmarks,permit_upload=0";
          };
        };
      };
      gamemode.enable = true;
      gamescope = {
        enable = true;
        capSysNice = false;
      };
    };
    # User tmpfiles creates a private writable log directory at login.
    systemd.user.tmpfiles.rules = [
      "d %h/.local/state/helix/game-benchmarks 0700 - - -"
    ];
    hardware.graphics.enable32Bit = true;
    services.pipewire.alsa.support32Bit = true;

    environment.systemPackages = with pkgs; [
      adwsteamgtk
      doomrunner
      doomRunnerCommand
      doomSetup
      falloutLondonSetup
      gameBenchmarkHistory
      gzdoom
      heroic
      # Lutris for Battle.net: Blizzard ships no native Linux client, and
      # Lutris's maintained community installer is the standard path. Lutris
      # manages its own Wine runner (fetched to ~/.local/share/lutris on
      # first use, never the Nix store or build time), so no separate Wine
      # package is installed here; winetricks is the one dependency Lutris
      # genuinely needs from outside its own runner management.
      lutris
      winetricks
      mangohud
      protonplus
      protontricks
      goverlay
      uzdoom
    ];

    environment.sessionVariables.DOOMWADDIR = "${doomRoot}/iwads";

    systemd.services.helix-doom-storage = helixLib.mkMountedDirectory {
      description = "Create the Doom library on GAMES_NVME";
      inherit (helix.gamesNvme) mountPoint;
      path = doomRoot;
      owner = helix.user;
      inherit (helix) group;
      mode = "0775";
    };
  };
}
