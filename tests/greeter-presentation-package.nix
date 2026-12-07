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
  if grep -Fq 'Keyboards.KWinVirtualKeyboard.visible)' "$shell/LockScreenUi.qml"; then
    grep -Fq 'onSleepRequested: sessionManagement.suspend()' "$shell/LockScreenUi.qml"
    grep -Fq 'onHibernateRequested: sessionManagement.hibernate()' "$shell/LockScreenUi.qml"
    grep -Fq 'sleepAvailable: sessionManagement.canSuspend' "$shell/LockScreenUi.qml"
    grep -Fq 'ScreenLocker.ActiveScreenMonitor {' "$shell/LockScreenUi.qml"
    grep -Fq 'root.clearPassword();' "$shell/LockScreenUi.qml"
  else
    grep -Fq 'onSleepRequested: root.suspendToRam()' "$shell/LockScreenUi.qml"
  fi
  grep -Fq 'restartAvailable: sessionManagement.canReboot' "$shell/LockScreenUi.qml"
  grep -Fq 'shutdownAvailable: sessionManagement.canShutdown' "$shell/LockScreenUi.qml"
  grep -Fq 'onRestartRequested: sessionManagement.requestReboot(SessionManagement.Skip)' "$shell/LockScreenUi.qml"
  grep -Fq 'onShutdownRequested: sessionManagement.requestShutdown(SessionManagement.Skip)' "$shell/LockScreenUi.qml"
  grep -Fq 'onTriggered: confirmation.ask(true)' "$shell/HelixPowerButton.qml"
  grep -Fq 'onTriggered: confirmation.ask(false)' "$shell/HelixPowerButton.qml"
  grep -Fq 'sddm.login(username, password, sessionButton.currentIndex)' "$login/Main.qml"
  grep -Fq 'onShutdownRequested: sddm.powerOff()' "$login/Main.qml"
  grep -Fq 'showClock=false' "$login/theme.conf"
  touch "$out"
''
