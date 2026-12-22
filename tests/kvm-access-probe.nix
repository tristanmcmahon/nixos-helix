# A sandboxed Nix build that needs the daemon's `kvm` system feature and
# reports whether it can open /dev/kvm read-write, as a nixos-test VM would.
# scripts/kvm-access-check.sh builds it with a fresh nonce after deployment.
{
  nonce ? "0",
}:
let
  pkgs = import <nixpkgs> { };
in
derivation {
  name = "helix-kvm-access-probe-${nonce}";
  system = "x86_64-linux";
  builder = "${pkgs.bash}/bin/bash";
  requiredSystemFeatures = [ "kvm" ];
  # Only shell built-ins: no tool needs to be on PATH.
  args = [
    "-c"
    ''if { exec 3<>/dev/kvm; } 2>/dev/null; then printf 'open\n' > "$out"; else printf 'denied\n' > "$out"; fi''
  ];
}
