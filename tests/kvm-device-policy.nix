# The effective KVM and vhost node permissions of the canonical configuration
# (tests/check-kvm-device-policy.py): the generated udev rules are replayed,
# and the real systemd-tmpfiles runs over the fully generated tmpfiles.d
# (every package and every environment.etc."tmpfiles.d/*" file). The result
# must be 0660 root:kvm, whatever any package adds.
let
  system = import <nixpkgs/nixos> { configuration = ../configuration.nix; };
  inherit (system) config pkgs;
  udevRules = config.environment.etc."udev/rules.d".source;
  tmpfiles = pkgs.lib.removeSuffix "/*" config.environment.etc."tmpfiles.d".source;
  etcTmpfiles = pkgs.lib.filterAttrs (
    name: entry: pkgs.lib.hasPrefix "tmpfiles.d/" name && entry.enable
  ) config.environment.etc;
in
pkgs.runCommand "helix-kvm-device-policy" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  # /etc/tmpfiles.d as booted: the packaged files, with each
  # environment.etc."tmpfiles.d/<name>" replacing the file of that name.
  mkdir tmpfiles.d
  cp -L ${tmpfiles}/*.conf tmpfiles.d/
  ${pkgs.lib.concatStrings (
    pkgs.lib.mapAttrsToList (name: entry: ''
      cp -L --remove-destination ${entry.source} tmpfiles.d/${pkgs.lib.escapeShellArg (baseNameOf name)}
    '') etcTmpfiles
  )}
  chmod -R u+w tmpfiles.d
  python3 -I ${./check-kvm-device-policy.py} ${udevRules} tmpfiles.d \
    ${config.systemd.package}/bin/systemd-tmpfiles | tee "$out"
''
