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

  # Run hamBay's own suite against the Helix package set, which pins a
  # different PySide6 from hamBay's flake.
  doCheck = true;
  checkPhase = ''
    runHook preCheck
    export QT_QPA_PLATFORM=offscreen HOME=$TMPDIR
    python -m unittest discover -s tests -t .
    runHook postCheck
  '';

  pythonImportsCheck = [ "hambay" ];

  meta = {
    description = "Native Qt showroom for the owner inbox";
    mainProgram = "hambay";
    platforms = lib.platforms.linux;
  };
}
