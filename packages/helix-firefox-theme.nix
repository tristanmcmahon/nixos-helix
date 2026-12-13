{ lib, pkgs }:

let
  source = ../config/theme/firefox;
  hostProgram = pkgs.writeShellScript "helix-firefox-theme-host" ''
    exec ${pkgs.python3}/bin/python3 ${source}/host.py
  '';
  manifest = pkgs.writeText "org.helix.firefox_theme.json" (
    builtins.toJSON {
      name = "org.helix.firefox_theme";
      description = "Read-only Helix palette";
      path = toString hostProgram;
      type = "stdio";
      allowed_extensions = [ "firefox-theme@helix.local" ];
    }
  );
  host = pkgs.runCommand "helix-firefox-theme-host" { } ''
    mkdir -p "$out/lib/mozilla/native-messaging-hosts"
    cp ${manifest} "$out/lib/mozilla/native-messaging-hosts/org.helix.firefox_theme.json"
  '';
  signedFile = source + "/signed.xpi";
  hashFile = source + "/signed.sha256";
  signed = builtins.pathExists signedFile;
  xpi =
    assert lib.assertMsg (signed == builtins.pathExists hashFile) "Firefox signed XPI and hash must be supplied together";
    if signed then
      assert lib.assertMsg (
        builtins.hashFile "sha256" signedFile == lib.removeSuffix "\n" (builtins.readFile hashFile)
      ) "Firefox signed XPI hash mismatch";
      pkgs.runCommand "helix-firefox-theme-signed" { nativeBuildInputs = [ pkgs.python3 ]; } ''
        python3 ${source}/verify-xpi.py ${signedFile} ${source}
        mkdir -p "$out"
        cp ${signedFile} "$out/helix-firefox-theme.xpi"
      ''
    else
      null;
in
assert lib.assertMsg (signed == builtins.pathExists hashFile) "Firefox signed XPI and hash must be supplied together";
{
  inherit host signed xpi;
}
