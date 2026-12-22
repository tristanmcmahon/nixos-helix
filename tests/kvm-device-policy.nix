# Replays the generated udev rules and tmpfiles.d of the canonical
# configuration (tests/check-kvm-device-policy.py): the effective mode of the
# KVM and vhost nodes must be 0660 root:kvm, whatever any package adds.
let
  system = import <nixpkgs/nixos> { configuration = ../configuration.nix; };
  inherit (system) config pkgs;
  udevRules = config.environment.etc."udev/rules.d".source;
  tmpfiles = pkgs.lib.removeSuffix "/*" config.environment.etc."tmpfiles.d".source;
in
pkgs.runCommand "helix-kvm-device-policy" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  python3 -I ${./check-kvm-device-policy.py} ${udevRules} ${tmpfiles} | tee "$out"
''
