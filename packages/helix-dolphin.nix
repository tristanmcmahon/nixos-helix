{ pkgs }:

pkgs.kdePackages.dolphin.overrideAttrs (old: {
  patches = (old.patches or [ ]) ++ [ ../config/dolphin/belligerent-simplicity.patch ];
  postInstall = (old.postInstall or "") + ''
    mkdir -p "$out/share/helix"
    printf '%s\n' 'Belligerent Simplicity' > "$out/share/helix/dolphin-presentation"
  '';
  passthru = (old.passthru or { }) // {
    helixBelligerentSimplicity = true;
  };
})
