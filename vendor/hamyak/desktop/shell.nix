{ pkgs ? import <nixpkgs> {} }:
let
  python = pkgs.python3.withPackages (ps: [ ps.pyside6 ps.cryptography ps.secretstorage ]);
in pkgs.mkShell {
  packages = [ python pkgs.qt6.qtbase pkgs.qt6.qtwayland pkgs.qt6.qtwebengine ];
  shellHook = ''
    export QT_PLUGIN_PATH="${pkgs.qt6.qtbase}/${pkgs.qt6.qtbase.qtPluginPrefix}:${pkgs.qt6.qtwayland}/${pkgs.qt6.qtbase.qtPluginPrefix}"
    # Resolve the Qt helper in its own Nix output rather than assuming Qt is monolithic.
    helper="$(find ${pkgs.qt6.qtwebengine} -name QtWebEngineProcess -type f -print -quit)"
    if [ -n "$helper" ]; then export QTWEBENGINEPROCESS_PATH="$helper"; fi
  '';
}
