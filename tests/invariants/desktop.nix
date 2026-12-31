context:
let
  inherit (context) config packageNames themePalette;
in
assert config.services.desktopManager.plasma6.enable;
assert builtins.elem "helix-desktop-prime" packageNames;
assert config.environment.etc ? "xdg/autostart/helix-desktop-prime.desktop";
assert builtins.elem "/etc/xdg" (
  context.lib.splitString ":" config.environment.sessionVariables.XDG_CONFIG_DIRS
);
assert
  config.environment.etc."xdg/powerdevilrc".text == ''
    [AC][SuspendAndShutdown]
    AutoSuspendAction[$i]=1
    AutoSuspendIdleTimeoutSec[$i]=1800
    SleepMode[$i]=1
  '';
assert builtins.length (builtins.filter (name: name == "dolphin") packageNames) == 1;
assert builtins.any (
  package: package.helixBelligerentSimplicity or false
) config.environment.systemPackages;
# Every Ghostty surface, not only the first, needs Ghostty's ssh wrapper, or
# SSH sends TERM=xterm-ghostty and Backspace/Delete break on remote hosts.
assert
  builtins.match ".*shell-integration/bash/ghostty\\.bash.*" config.programs.bash.interactiveShellInit
  != null;
assert config.services.displayManager.sddm.enable;
# Hot Dog Stand stays opt-in: helix-theme random never selects it.
assert !(import ../../config/theme/palettes.nix).themes.hotdog.random;
assert
  config.services.displayManager.generic.execCmd != ""
  && builtins.match ".*[Ss][Dd][Dd][Mm].*" config.services.displayManager.generic.execCmd != null;
assert config.security.wrappers.op.source != "";
assert config.security.wrappers."1Password-BrowserSupport".source != "";
assert config.services.xserver.videoDrivers == [ "nvidia" ];
assert config.hardware.graphics.enable;
assert config.hardware.graphics.enable32Bit;
assert config.hardware.nvidia.modesetting.enable;
assert config.hardware.nvidia.open;
assert config.hardware.nvidia.powerManagement.enable;
assert config.programs.steam.enable;
assert builtins.elem "helix-game-benchmarks" packageNames;
assert builtins.elem "mangohud" packageNames;
assert builtins.elem "d %h/.local/state/helix/game-benchmarks 0700 - - -"
  config.systemd.user.tmpfiles.rules;
assert config.programs.gamemode.enable;
assert config.programs.gamescope.enable;
assert !config.programs.gamescope.capSysNice;
assert config.hardware.steam-hardware.enable;
assert config.hardware.bluetooth.enable;
assert !config.hardware.xpadneo.enable;
assert builtins.elem "hid_playstation" config.boot.kernelModules;
assert builtins.elem "hid_xpadneo" config.boot.blacklistedKernelModules;
assert config.programs._1password.enable;
assert config.programs._1password-gui.enable;
assert config.programs._1password-gui.polkitPolicyOwners == [ "tristan" ];
assert config.programs.chromium.enable;
assert
  config.programs.chromium.extensions == [
    "aeblfdkhhhdcdjpifhhbdiojplfjncoa"
    "eimadpbcbfnmbkopoojfekhnkhdbieeh"
  ];
assert config.programs.chromium.extraOpts.BrowserThemeColor == themePalette.background;
assert !config.programs.chromium.extraOpts.PasswordManagerEnabled;
assert config.programs.firefox.enable;
assert !config.programs.firefox.policies.OfferToSaveLogins;
assert builtins.hasAttr "addon@darkreader.org" config.programs.firefox.policies.ExtensionSettings;
assert config.programs.firefox.preferences."ui.systemUsesDarkTheme" == 1;
assert config.services.displayManager.sddm.theme == "helix-graphite-fern";
assert config.programs.dconf.enable;
# Login applies the theme once, from the session rotation, not twice.
assert !(config.systemd.user.services ? helix-graphite-fern-theme);
assert config.systemd.user.services.helix-ghostty-config.unitConfig.ConditionUser == "tristan";
assert builtins.elem "HOME=/home/tristan"
  config.systemd.user.services.helix-ghostty-config.serviceConfig.Environment;
assert builtins.elem "XDG_CONFIG_HOME=/home/tristan/.config"
  config.systemd.user.services.helix-ghostty-config.serviceConfig.Environment;
assert builtins.all (name: builtins.elem name packageNames) [
  "ghostty-profile"
  "ghostty-surface-profile"
  "ghostty-surface-shell"
  "ghostty-theme"
];
# Eight Ghostty profiles are installed, one per hand-tuned file plus Main.
assert
  builtins.length (
    builtins.filter (name: builtins.match "helix/ghostty/profiles/.*\\.ghostty" name != null) (
      builtins.attrNames config.environment.etc
    )
  ) == 8;
assert !(builtins.elem "ghostty-split-profile" packageNames);
assert !(builtins.hasAttr "GTK_THEME" config.environment.variables);
assert !(builtins.hasAttr "QT_STYLE_OVERRIDE" config.environment.variables);
assert !(builtins.hasAttr "QT_QPA_PLATFORMTHEME" config.environment.variables);
assert builtins.all (name: builtins.elem name packageNames) [
  "spotify"
  "vlc"
  "haruna"
  "strawberry"
  "plex-desktop"
  "gridplayer"
];
assert builtins.all (name: builtins.elem name packageNames) [
  "signal-desktop"
  "ollama"
  "helix-ollama-update-models"
];
assert !(builtins.elem "pidgin" packageNames);
assert builtins.any (name: builtins.match "mpv.*" name != null) packageNames;
assert !(builtins.elem "plexmediaserver" packageNames);
assert builtins.hasAttr "ckb-next" config.systemd.services;
# hamShell (Meta+Space) died on every reboot while it was hand-started
# (2026-12-28, 2026-12-31): it must start with the session and be activatable.
assert builtins.elem "graphical-session.target"
  config.systemd.user.services.helix-hamshell.wantedBy;
assert config.systemd.user.services.helix-hamshell.serviceConfig.BusName == "org.helix.hamShell";
assert builtins.any (
  p: (p.name or "") == "org.helix.hamShell.service"
) config.services.dbus.packages;
# hamShell glass (owner visual acceptance 2026-12-31). The opacity must reach
# Ghostty as its own shell-quoted argument: an earlier experiment merged two
# flags into one argv element, Ghostty rejected the value and stayed opaque.
# Top-left half, 28% high; no blur request (KWin's Blur effect is off on Helix,
# so a request would be a silent no-op); the left-anchoring Ghostty build.
assert
  let
    exec = config.systemd.user.services.helix-hamshell.serviceConfig.ExecStart;
  in
  context.lib.hasInfix "'--background-opacity=0.85' " exec
  && context.lib.hasInfix "'--quick-terminal-size=28%%,50%%'" exec
  && !(context.lib.hasInfix "background-blur" exec)
  && !(context.lib.hasInfix "--background-opacity=0.85 --" exec);
assert
  builtins.match ".*/nix/store/[a-z0-9]+-ghostty-1\\.4\\.0/bin/ghostty .*" config.systemd.user.services.helix-hamshell.serviceConfig.ExecStart
  != null;
true
