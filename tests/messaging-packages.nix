# Check actual package outputs, without building the full system or
# launching a client, creating an account, or reading a user profile.
let
  pkgs = import (import ../nixpkgs.nix) { };
in
pkgs.runCommand "helix-messaging-package-check" { } ''
  test -x ${pkgs.gajim}/bin/gajim
  test -x ${pkgs.kdePackages.konversation}/bin/konversation
  grep -Rqs '^Name=.*Gajim' ${pkgs.gajim}/share/applications
  grep -Rqs '^Name=.*Konversation' ${pkgs.kdePackages.konversation}/share/applications
  for package in ${pkgs.gajim} ${pkgs.kdePackages.konversation}; do
    for dir in "$package/etc/xdg/autostart" "$package/share/autostart"; do
      if test -d "$dir"; then
        test -z "$(find -L "$dir" -name '*.desktop' -print -quit)"
      fi
    done
  done
  printf 'Gajim and Konversation package/desktop/autostart checks passed\n'
  touch "$out"
''
