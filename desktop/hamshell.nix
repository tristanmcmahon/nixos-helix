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
#
# Glass (owner visual acceptance 2026-12-31): the top-left half of DP-3, 28% of
# the height, flush with the right-hand panel, at 85% background opacity with
# fully opaque text. Two findings behind the shape of this change:
#   * Ghostty's own layer-shell placement centres a top-anchored quick terminal;
#     the small patch below anchors it to the left edge and ignores panels'
#     reserved zones. It is byte-for-byte the build preview/hamshell-descent
#     produced, so switching reuses that store path: no Ghostty recompilation.
#   * No blur: Helix deliberately disables KWin's Blur effect (desktop/theme.nix),
#     so KWin offers ext-background-effect-v1 with no blur capability and a blur
#     request would be a silent no-op. Translucency alone is what was accepted.
#   * The earlier "glass" experiment never became translucent because its
#     launcher passed "--background-opacity=0.85 --window-decoration=none" as ONE
#     argument, which Ghostty rejects; every argument here is its own list item,
#     and the invariant test checks the exact opacity argument.
# Rollback: revert this commit (or boot the previous generation); the previous
# geometry was 28%,72% with the stock pkgs.ghostty and no opacity.
let
  helix = import ../config/helix.nix;
  app = "org.helix.hamShell";
  ghostty = pkgs.ghostty.overrideAttrs (old: {
    postPatch = (old.postPatch or "") + ''
      cat >> pkg/gtk4-layer-shell/src/main.zig <<'ZIG'

      pub fn ignoreReservedEdges(window: *gtk.Window) void {
          c.gtk_layer_set_exclusive_zone(@ptrCast(window), -1);
      }
      ZIG
      substituteInPlace src/apprt/gtk/winproto/wayland.zig \
        --replace-fail 'if (edge == anchored) {' 'if (edge == anchored or edge == .left) {' \
        --replace-fail 'const anchored_edge: ?layer_shell.ShellEdge' 'layer_shell.ignoreReservedEdges(window);
      const anchored_edge: ?layer_shell.ShellEdge'
    '';
  });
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
    "--quick-terminal-size=28%,50%"
    "--quick-terminal-autohide=false"
    "--quick-terminal-keyboard-interactivity=on-demand"
    "--gtk-quick-terminal-layer=top"
    "--gtk-quick-terminal-namespace=hamshell"
    "--background-opacity=0.85"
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
      ExecStart = "${ghostty}/bin/ghostty ${
        lib.replaceStrings [ "%" ] [ "%%" ] (lib.escapeShellArgs args)
      }";
      ExecReload = "${pkgs.coreutils}/bin/kill -USR2 $MAINPID";
      Restart = "on-failure";
      RestartSec = 2;
      TimeoutStartSec = 20;
    };
  };
}
