{
  lib,
  python3Packages,
  qt6,
}:

# hamBay is the owner's native showroom for the owner inbox. Helix only
# packages it; hamBay and the inbox's own repository own every decision and the signing ceremony.
# The ceremony resolves ssh-keygen from /run/current-system/sw/bin, not from
# this wrapper, so the system OpenSSH that the 1Password agent is used with
# stays the only signer.
python3Packages.buildPythonApplication {
  pname = "hambay";
  version = "0.1.0";
  pyproject = true;
  src = ../vendor/hambay;

  build-system = [ python3Packages.setuptools ];
  dependencies = [ python3Packages.pyside6 ];

  nativeBuildInputs = [ qt6.wrapQtAppsHook ];
  buildInputs = [
    qt6.qtbase
    qt6.qtsvg
    qt6.qtwayland
  ];

  # Python entry points are wrapped by makeWrapper; give them the Qt wrapper
  # arguments instead of wrapping twice.
  dontWrapQtApps = true;
  preFixup = ''
    makeWrapperArgs+=("''${qtWrapperArgs[@]}")
  '';

  postInstall = ''
    install -Dm644 hambay/data/hambay.desktop $out/share/applications/hambay.desktop
    install -Dm644 hambay/data/hambay.svg $out/share/icons/hicolor/scalable/apps/hambay.svg
  '';

  # hamBay's unit suite is not vendored: this repository is public and the
  # suite is not, so it runs only in hamBay's own repository, against
  # hamBay's flake. The build proves that every installed module, the Qt
  # window included, imports against the Helix package set, which pins a
  # different PySide6.
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    export QT_QPA_PLATFORM=offscreen HOME=$TMPDIR
    cd "$TMPDIR"
    python - <<'EOF'
    import importlib, pkgutil
    import hambay
    names = [m.name for m in pkgutil.walk_packages(hambay.__path__, "hambay.")]
    assert "hambay.app.main" in names and "hambay.ceremony" in names, names
    for name in names:
        if name != "hambay.__main__":
            importlib.import_module(name)
    print(f"imported {len(names) - 1} hambay modules")
    EOF
    runHook postCheck
  '';

  pythonImportsCheck = [ "hambay" ];

  meta = {
    description = "Native Qt showroom for the owner inbox";
    mainProgram = "hambay";
    platforms = lib.platforms.linux;
  };
}
