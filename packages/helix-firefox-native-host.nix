{ pkgs }:
let
  host = pkgs.writeShellScriptBin "helix-firefox-palette-host" ''
    exec ${pkgs.python3}/bin/python3 ${../adapters/firefox/host.py}
  '';
in pkgs.runCommand "helix-firefox-native-host" { } ''
  mkdir -p "$out/lib/mozilla/native-messaging-hosts"
  cat > "$out/lib/mozilla/native-messaging-hosts/org.helix.appearance.json" <<'JSON'
  ${builtins.toJSON {
    name = "org.helix.appearance";
    description = "Read-only Helix palette";
    path = "${host}/bin/helix-firefox-palette-host";
    type = "stdio";
    allowed_extensions = [ "helix-appearance@helix.local" ];
  }}
  JSON
''
