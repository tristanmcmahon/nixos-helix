#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=scripts/golden-boot-entry.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/golden-boot-entry.sh"
esp=$(mktemp -d)
trap 'rm -rf -- "$esp"' EXIT
mkdir -p "$esp/loader/entries" "$esp/EFI/nixos"
touch "$esp/EFI/nixos/kernel" "$esp/EFI/nixos/initrd"
closure=/nix/store/fixture-golden
legacy="$esp/loader/entries/nixos-helix-golden-generation-2.conf"
entry() {
  printf 'title NixOS [helix-golden]\nversion Generation 2 fixture\nlinux /EFI/nixos/kernel\ninitrd /EFI/nixos/initrd\noptions init=%s/init' "$1"
}
check() { golden_find_boot_entry "$esp" helix-golden 2 "$closure" >/dev/null; }
reject() { if check; then echo 'unexpected acceptance' >&2; exit 1; fi; }
entry "$closure" > "$legacy"
check
entry /nix/store/wrong > "$legacy"
reject
entry "$closure" > "$legacy"
hash=$(sha256sum "$legacy"); hash=${hash%% *}
hashed="$esp/loader/entries/nixos-$hash.conf"
mv "$legacy" "$hashed"
check
cp "$hashed" "$legacy"
reject
rm "$legacy"
mv "$hashed" "$esp/loader/entries/nixos-$hash+3.conf"
reject
mv "$esp/loader/entries/nixos-$hash+3.conf" "$hashed"
printf '\n# tampered\n' >> "$hashed"
reject
entry "$closure" > "$hashed"
rm "$esp/EFI/nixos/initrd"
reject
touch "$esp/EFI/nixos/initrd"
check
echo 'Golden entry compatibility fixtures: PASS'
