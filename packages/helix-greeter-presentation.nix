# Copy only the upstream shell data and SDDM theme, not Plasma binaries.
# Prefer the real store data directory in XDG_DATA_DIRS for KPackage discovery.
{ pkgs, themeFamily }:
let
  palettes = import ../config/theme/palettes.nix;
  palette = palettes.base;
  fernLockscreen = "${themeFamily}/generated/fern/lockscreen.svg";
  presentation = ../config/theme/greeter;
in
pkgs.runCommand "helix-greeter-presentation" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  shell=$out/share/plasma/shells/org.kde.plasma.desktop
  login=$out/share/sddm/themes/helix-graphite-fern
  mkdir -p "$shell" "$login"
  cp -rL ${pkgs.kdePackages.plasma-desktop}/share/plasma/shells/org.kde.plasma.desktop/. "$shell/"
  cp -rL ${pkgs.kdePackages.plasma-desktop}/share/sddm/themes/breeze/. "$login/"
  chmod -R u+w "$shell" "$login"
  python3 ${../scripts/patch-greeter-presentation.py} lock "$shell/contents/lockscreen/LockScreenUi.qml"
  python3 ${../scripts/patch-greeter-presentation.py} login "$login/Main.qml"
  for component in HelixPowerButton.qml HelixWallpaperFader.qml; do
    install -m 444 "${presentation}/$component" "$shell/contents/lockscreen/$component"
    install -m 444 "${presentation}/$component" "$login/$component"
  done
  cat > "$login/theme.conf" <<EOF
  [General]
  showlogo=hidden
  showClock=false
  type=image
  color=${palette.background}
  fontSize=10
  background=${fernLockscreen}
  needsFullUserModel=false
  EOF
''
