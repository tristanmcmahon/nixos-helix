{
  python3,
  runCommand,
}:

# hamLife's contained verification runs a candidate pull request's own tests
# in a bubblewrap sandbox. The Ham desktop applications (hamBay, hamTunes and
# hamYak's desktop) test with PySide6, and hamYak also with cryptography. The
# plain system python3 has neither, so on 2026-12-24 hamBay#48 had every one
# of its tests skipped and hamTunes#49 could not import its Qt test module,
# and both reached the owner unverified. This is the same pinned python3 with
# those test dependencies, installed under one distinct name so that nothing
# else on Helix changes interpreter.
#
# hamLife owns how it is used: it looks the name up only in
# /run/current-system/sw/bin, resolves it to its store path, mounts nothing
# new and runs Qt headless (QT_QPA_PLATFORM=offscreen). Helix only provides
# the interpreter. PySide6 is already in the system closure through hamBay.
let
  python = python3.withPackages (ps: [
    ps.pyside6
    ps.cryptography
  ]);
in
runCommand "hamlife-verify-python3"
  {
    meta.mainProgram = "hamlife-verify-python3";
  }
  ''
    mkdir -p $out/bin
    ln -s ${python}/bin/python3 $out/bin/hamlife-verify-python3
    # The build fails unless the installed name starts Qt headless, as the
    # verification sandbox will.
    HOME=$TMPDIR QT_QPA_PLATFORM=offscreen $out/bin/hamlife-verify-python3 -I -c '
    import cryptography
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    assert app.platformName() == "offscreen", app.platformName()
    '
  ''
