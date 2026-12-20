{
  lib,
  stdenvNoCC,
  makeWrapper,
  python3,
}:

# The owner's hamComp command (status, progress, install, play, accept). hamComp
# owns all of its behaviour; Helix only installs the reviewed snapshot in
# vendor/hamcomp. hamComp runs from its source tree, not as an installed Python
# package, because it finds its manifests and recipes next to its modules; this
# keeps the CLI on the same reviewed manifests and recipes as the release, not on
# a mutable checkout. The discovery worker is built separately from a fixed
# subset of modules (services/hamcomp-discovery.nix), so this package never
# changes the qualified worker closure.
stdenvNoCC.mkDerivation {
  pname = "hamcomp";
  version = "0-unstable";
  src = lib.fileset.toSource {
    root = ../vendor/hamcomp;
    fileset = lib.fileset.unions [
      ../vendor/hamcomp/hamcomp
      ../vendor/hamcomp/manifests
      ../vendor/hamcomp/recipes
    ];
  };

  nativeBuildInputs = [ makeWrapper ];

  installPhase = ''
    runHook preInstall
    mkdir -p $out/share/hamcomp $out/bin
    cp -R hamcomp manifests recipes $out/share/hamcomp/
    # build, install and play reach nix-shell, bubblewrap and the game through
    # the system PATH, as the checkout's own bin/hamcomp does.
    makeWrapper ${python3}/bin/python3 $out/bin/hamcomp \
      --add-flags "-m hamcomp" \
      --prefix PYTHONPATH : $out/share/hamcomp \
      --set-default HAMCOMP_MANIFESTS $out/share/hamcomp/manifests
    runHook postInstall
  '';

  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    HOME=$TMPDIR $out/bin/hamcomp --help | grep -q progress
    HOME=$TMPDIR $out/bin/hamcomp check
    runHook postInstallCheck
  '';

  meta = {
    description = "hamComp game library command (reviewed snapshot)";
    mainProgram = "hamcomp";
    platforms = lib.platforms.linux;
  };
}
