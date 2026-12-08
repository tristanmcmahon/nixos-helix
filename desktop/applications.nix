{ pkgs, ... }:

{
  # Plasma already supplies Dolphin and Ark; these are the additional
  # graphical applications required by the base desktop.
  environment.systemPackages = [
    # Chrome remains separate from Chromium, which is owned by programs.chromium.
    pkgs.google-chrome
    pkgs.obsidian
    pkgs.signal-desktop
    # Pidgin was removed upstream in 26.11; the owner no longer uses it.
  ];
}
