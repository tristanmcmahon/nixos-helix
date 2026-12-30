{ lib, pkgs, ... }:

let
  # The Helix panel applets (hamStatus, Helix Activity, Helix Tasks, Helix
  # Power Knob) as one
  # system-provided KPackage tree, so a rebuild — not a manual kpackagetool6
  # install — decides which version the panel runs. Only the package payload
  # (metadata.json and contents/) is shipped; install.sh and READMEs stay in
  # the repository for development previews. The knob (hamLife #831) is
  # preview-only: it runs `helix-environment knob status` and a dry-run
  # `knob set` only; it never applies. Shipping it enables no unit and
  # applies no limit; scripts/panel-consolidate.py add-knob places it,
  # attended.
  plasmoids = pkgs.runCommand "helix-plasmoids" { } ''
    for id in org.alienrobot.hamstatus org.alienrobot.helixactivity org.alienrobot.helixtasks org.alienrobot.helixknob; do
      mkdir -p "$out/share/plasma/plasmoids/$id"
      cp ${../plasmoids}/$id/metadata.json "$out/share/plasma/plasmoids/$id/"
      cp -r ${../plasmoids}/$id/contents "$out/share/plasma/plasmoids/$id/"
    done
  '';
in
{
  environment = {
    # As with the Helix Plasma Style: KPackage must discover a real package
    # directory, not the merged profile whose symlinks fail its containment
    # checks. A copy in ~/.local/share/plasma/plasmoids still takes precedence
    # (XDG_DATA_HOME is searched first); scripts/plasmoids-adopt-system.sh
    # retires those stale user copies once, reversibly.
    sessionVariables.XDG_DATA_DIRS = lib.mkBefore [ "${plasmoids}/share" ];
    systemPackages = [ plasmoids ];
  };
}
