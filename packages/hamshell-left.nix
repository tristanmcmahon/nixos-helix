{ pkgs ? import (import ../nixpkgs.nix) { }, palette ? "fern" }:

let
  app = "org.helix.hamShellLeft";
  ghostty = pkgs.ghostty.overrideAttrs (old: {
    postPatch = (old.postPatch or "") + ''
      cat >> pkg/gtk4-layer-shell/src/main.zig <<'ZIG'

      pub fn ignoreReservedEdges(window: *gtk.Window) void {
          c.gtk_layer_set_exclusive_zone(@ptrCast(window), -1);
      }
      ZIG
      substituteInPlace src/apprt/gtk/winproto/wayland.zig \
        --replace-fail 'const slide_location: org.KdeKwinSlide.Location = switch (anchored) {
                      .top => .top,' 'const slide_location: org.KdeKwinSlide.Location = switch (anchored) {
                      .top => .left,' \
        --replace-fail 'if (edge == anchored) {' 'if (edge == anchored or edge == .left) {' \
        --replace-fail 'const anchored_edge: ?layer_shell.ShellEdge' 'layer_shell.ignoreReservedEdges(window);
      const anchored_edge: ?layer_shell.ShellEdge'
    '';
  });
  args = [
    "--config-default-files=false"
    "--config-file=/etc/helix/themes/${palette}/ghostty.ghostty"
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
    "--gtk-quick-terminal-namespace=hamshell-left"
    "--background-opacity=0.88"
    "--window-decoration=none"
    "--window-padding-x=24"
    "--window-padding-y=18"
    "--font-size=16"
    "--cursor-style=block"
    "--cursor-style-blink=false"
    "--confirm-close-surface=true"
  ];
in
pkgs.writeShellScriptBin "slide" ''
  set -eu
  unit=helix-hamshell-left.service
  if ! systemctl --user is-active --quiet "$unit"; then
    systemd-run --user --collect --unit="$unit" --property=Type=dbus \
      --property=BusName=${app} --property=PartOf=graphical-session.target \
      --working-directory="$HOME" --setenv="WAYLAND_DISPLAY=$WAYLAND_DISPLAY" \
      ${ghostty}/bin/ghostty ${pkgs.lib.escapeShellArgs args}
  fi
  busctl --user call ${app} /org/helix/hamShellLeft org.gtk.Actions Activate \
    'sava{sv}' toggle-quick-terminal 0 0
''
