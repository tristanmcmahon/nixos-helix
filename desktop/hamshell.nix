{ lib, pkgs, ... }:

# hamShell: the Meta+Space drop-down quick terminal, a dedicated Ghostty
# instance that owns org.helix.hamShell on the session bus. The Meta+Space
# binding (net.local.busctl.desktop) activates its toggle-quick-terminal
# GAction over D-Bus.
#
# Until 2026-12-31 it was a hand-started Ghostty, so every reboot killed it and
# Meta+Space failed with "The name is not activatable" (2026-12-28 and again
# 2026-12-31). It now starts with the graphical session and is D-Bus
# activatable, so the shortcut also revives it after a crash or a manual stop.
let
  helix = import ../config/helix.nix;
  app = "org.helix.hamShell";
  args = [
    "--config-default-files=false"
    "--config-file=${helix.configHome}/helix/theme/current/ghostty.ghostty"
    "--class=${app}"
    "--gtk-single-instance=true"
    "--initial-window=false"
    "--quit-after-last-window-closed=false"
    "--async-backend=epoll"
    "--command=direct:/run/current-system/sw/bin/bash"
    "--shell-integration=bash"
    "--shell-integration-features=ssh-env"
    "--quick-terminal-position=top"
    "--quick-terminal-size=28%,72%"
    "--quick-terminal-autohide=false"
    "--quick-terminal-keyboard-interactivity=on-demand"
    "--gtk-quick-terminal-layer=top"
    "--gtk-quick-terminal-namespace=hamshell"
    "--window-decoration=none"
    "--window-padding-x=24"
    "--window-padding-y=18"
    "--font-size=16"
    "--cursor-style=block"
    "--cursor-style-blink=false"
    "--confirm-close-surface=true"
  ];
  # Session-bus activation file: a toggle with no running instance starts the
  # systemd unit instead of failing.
  activation = pkgs.writeTextDir "share/dbus-1/services/${app}.service" ''
    [D-BUS Service]
    Name=${app}
    Exec=/run/current-system/sw/bin/false
    SystemdService=helix-hamshell.service
  '';
in
{
  services.dbus.packages = [ activation ];

  systemd.user.services.helix-hamshell = {
    description = "hamShell quick terminal (Meta+Space)";
    wantedBy = [ "graphical-session.target" ];
    partOf = [ "graphical-session.target" ];
    after = [
      "graphical-session.target"
      "helix-ghostty-config.service"
    ];
    unitConfig = {
      ConditionUser = helix.user;
      # The published theme palette; without it Ghostty would start unstyled.
      ConditionPathExists = "${helix.configHome}/helix/theme/current/ghostty.ghostty";
    };
    # No unit PATH: the terminal's shell inherits the session PATH that Plasma
    # imports into the user manager, as an ordinary Ghostty window does.
    environment.PATH = lib.mkForce null;
    serviceConfig = {
      Type = "dbus";
      BusName = app;
      WorkingDirectory = helix.home;
      # Ghostty 1.4.0 exits 1 with no message on +validate-config with CLI
      # options, so the arguments are not pre-validated.
      # "%" is a systemd specifier: 28%,72% must reach Ghostty as written.
      ExecStart = "${pkgs.ghostty}/bin/ghostty ${
        lib.replaceStrings [ "%" ] [ "%%" ] (lib.escapeShellArgs args)
      }";
      ExecReload = "${pkgs.coreutils}/bin/kill -USR2 $MAINPID";
      Restart = "on-failure";
      RestartSec = 2;
      TimeoutStartSec = 20;
    };
  };
}
