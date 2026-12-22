{ pkgs ? import <nixpkgs> {} }:
let
  python = pkgs.python3.withPackages (ps: [ ps.pyside6 ps.cryptography ps.secretstorage ]);
  src = pkgs.lib.cleanSourceWith {
    src = ../.;
    filter = path: type:
      let name = baseNameOf path; in
      !(builtins.elem name [ ".git" "result" "__pycache__" ".pytest_cache" ]);
  };
  launcher = pkgs.writeShellScript "hamYak-launch" ''
    export QT_PLUGIN_PATH="${pkgs.qt6.qtbase}/${pkgs.qt6.qtbase.qtPluginPrefix}:${pkgs.qt6.qtwayland}/${pkgs.qt6.qtbase.qtPluginPrefix}"
    helper=$(${pkgs.findutils}/bin/find ${pkgs.qt6.qtwebengine} -name QtWebEngineProcess -type f -print -quit)
    if [ -n "$helper" ]; then export QTWEBENGINEPROCESS_PATH="$helper"; fi
    export HAMYAK_SIGNAL_CLI=${pkgs.signal-cli}/bin/signal-cli
    version=$("$HAMYAK_SIGNAL_CLI" --version)
    case "$version" in
      *0.14.10) ;;
      *) echo "Unqualified Signal CLI version; expected 0.14.10" >&2; exit 1 ;;
    esac
    exec ${python}/bin/python3 ${src}/desktop/hamyak.py --app
  '';
in pkgs.runCommand "hamYak-desktop" { nativeBuildInputs = [ python pkgs.nodejs ]; } ''
  export PYTHONDONTWRITEBYTECODE=1
  cd ${src}
  python3 -m unittest discover -s tests
  mkdir -p "$out/bin" "$out/share/applications"
  ln -s ${launcher} "$out/bin/hamYak"
  cat > "$out/share/applications/org.helix.hamYak.desktop" <<EOF
  [Desktop Entry]
  Type=Application
  Name=hamYak
  Comment=Helix messaging workspace
  Exec=$out/bin/hamYak
  Icon=org.helix.hamYak
  Terminal=false
  Categories=Network;InstantMessaging;
  StartupWMClass=org.helix.hamYak
  EOF
''
