{ pkgs, ... }:

{
  # Plasma already supplies Dolphin and Ark; these are the additional
  # graphical applications required by the base desktop.
  environment.systemPackages = [
    # Chrome remains separate from Chromium, which is owned by programs.chromium.
    pkgs.google-chrome
    pkgs.obsidian
    pkgs.signal-desktop
    # Pidgin 2 was removed in 26.11 with GTK2. Preserve the supported IRC
    # and XMPP use cases without importing an older Nixpkgs or changing
    # user accounts. See docs/nixos-2611-messaging.md for acceptance limits.
    pkgs.gajim
    pkgs.kdePackages.konversation
  ];
}
