{ pkgs }:

# helix-estate: the Gaze estate dashboard (owner request 2026-12-25). One Qt WebEngine process with four fixed-title
# windows that Gaze binds by app id org.helix.estate and caption, and launches itself when they are missing. Data comes
# read-only from the Netdata parent, Helix's hwmon and hamLife's programme ledger (through hamLife's own loader in the
# pilot checkout). The browser profile is off the record, so it writes nothing to disk.
let
  python = pkgs.python3.withPackages (ps: [ ps.pyside6 ]);
  src = pkgs.lib.cleanSourceWith {
    src = ./helix-estate;
    filter = path: type: !(builtins.elem (baseNameOf path) [ "__pycache__" ]);
  };
  launcher = pkgs.writeShellScript "helix-estate-launch" ''
    export QT_PLUGIN_PATH="${pkgs.qt6.qtbase}/${pkgs.qt6.qtbase.qtPluginPrefix}:${pkgs.qt6.qtwayland}/${pkgs.qt6.qtbase.qtPluginPrefix}"
    helper=$(${pkgs.findutils}/bin/find ${pkgs.qt6.qtwebengine} -name QtWebEngineProcess -type f -print -quit)
    if [ -n "$helper" ]; then export QTWEBENGINEPROCESS_PATH="$helper"; fi
    export PATH=${pkgs.systemd}/bin:$PATH
    exec ${python}/bin/python3 ${src}/estate.py "$@"
  '';
in
pkgs.runCommand "helix-estate" { nativeBuildInputs = [ python ]; } ''
  export PYTHONDONTWRITEBYTECODE=1
  python3 -c 'import ast, sys; ast.parse(open(sys.argv[1]).read())' ${src}/estate.py
  mkdir -p "$out/bin" "$out/share/applications"
  ln -s ${launcher} "$out/bin/helix-estate"
  cat > "$out/share/applications/org.helix.estate.desktop" <<EOF
  [Desktop Entry]
  Type=Application
  Name=Estate
  Comment=Helix estate dashboard for the Gaze Plane
  Exec=$out/bin/helix-estate
  Icon=utilities-system-monitor
  Terminal=false
  Categories=System;Monitor;
  StartupWMClass=org.helix.estate
  EOF
''
