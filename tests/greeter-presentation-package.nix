let
  pkgs = import (import ../nixpkgs.nix) { };
  themeFamily = import ../packages/helix-theme-family.nix { inherit pkgs; };
  greeter = import ../packages/helix-greeter-presentation.nix {
    inherit pkgs themeFamily;
  };
in
pkgs.runCommand "helix-greeter-presentation-check" { } ''
  shell=${greeter}/share/plasma/shells/org.kde.plasma.desktop/contents/lockscreen
  login=${greeter}/share/sddm/themes/helix-graphite-fern
  for surface in "$shell" "$login"; do
    test -r "$surface/HelixPowerButton.qml"
    test -r "$surface/HelixWallpaperFader.qml"
    grep -Fq 'popupType: QQC2.Popup.Item' "$surface/HelixPowerButton.qml"
  done
  grep -Fq 'showUserList: false' "$shell/LockScreenUi.qml"
  grep -Fq 'onPasswordResult: password => {' "$shell/LockScreenUi.qml"
  grep -Fq 'onSleepRequested: root.suspendToRam()' "$shell/LockScreenUi.qml"
  if grep -Eq 'on(Restart|Shutdown)Requested:' "$shell/LockScreenUi.qml"; then
    echo "Locked session acquired new power actions" >&2
    exit 1
  fi
  grep -Fq 'sddm.login(username, password, sessionButton.currentIndex)' "$login/Main.qml"
  grep -Fq 'onShutdownRequested: sddm.powerOff()' "$login/Main.qml"
  grep -Fq 'showClock=false' "$login/theme.conf"
  touch "$out"
''
