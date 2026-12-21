{ pkgs, ... }:

{
  imports = [
    ./workspace.nix
    ./plasmoids.nix
  ];

  services.displayManager.sddm.enable = true;
  services.desktopManager.plasma6.enable = true;

  # Helix does not use the KDE PIM suite or desktop-hosted remote access. Ark,
  # Dolphin, Spectacle, portals, removable media, and wallet support remain.
  programs.kde-pim.enable = false;
  environment = {
    plasma6.excludePackages = with pkgs.kdePackages; [
      discover
      elisa
      krdp
      dolphin
    ];
    systemPackages = [ (import ../packages/helix-dolphin.nix { inherit pkgs; }) ];

    # hamLife #134: move the Overview hot corner from top-left (the KWin
    # default, ElectricTopLeft = 7) to top-right (ElectricTopRight = 1). Not
    # immutable, so System Settings can still override it.
    etc."xdg/kwinrc".text = ''
      [Effect-overview]
      BorderActivate=1
    '';
  };
}
