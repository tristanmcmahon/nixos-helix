{ lib, pkgs, ... }:

let
  helix = import ../config/helix.nix;
  workspace = pkgs.writeShellScriptBin "helix-desktop-prime" ''
    export PATH="${
      lib.makeBinPath [
        pkgs.coreutils
        pkgs.jq
        pkgs.systemd
        pkgs.util-linux
        pkgs.kdePackages.kde-cli-tools
      ]
    }:$PATH"
    export HELIX_WORKSPACE_SCRIPT=${../config/workspace/recall.js}
    export HELIX_WORKSPACE_USER=${lib.escapeShellArg helix.user}
    exec ${pkgs.bash}/bin/bash ${../scripts/workspace-recall.sh} "$@"
  '';
in
{
  environment.systemPackages = [ workspace ];
  environment.etc."xdg/helix/desktop-prime-hamyak".text = ''
    # Commissions hamYak as the combined Prime messaging slot at login.
  '';
  environment.etc."xdg/autostart/helix-desktop-prime.desktop".text = ''
    [Desktop Entry]
    Type=Application
    Name=Desktop Prime
    Comment=Restore the canonical Helix recreational workspace
    Exec=${workspace}/bin/helix-desktop-prime --login
    OnlyShowIn=KDE;
    NoDisplay=true
  '';
}
