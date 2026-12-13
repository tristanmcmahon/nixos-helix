#!/usr/bin/env bash

set -euo pipefail

# Behavioural test for hamcomp-discovery-egress-refresh with stubbed getent and
# nft: only public addresses may reach the allow-set, and a missing resolver
# tool must be an error rather than an empty set.
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
script=$repo_root/scripts/hamcomp-discovery-egress-refresh.sh
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/bin"
cat >"$work/bin/getent" <<'STUB'
#!/bin/sh
case "$1" in
ahostsv4) printf '%s\n' "4.237.22.34 STREAM h" "4.237.22.34 DGRAM" "140.82.112.5 STREAM h" \
  "192.168.1.8 STREAM h" "127.0.0.1 STREAM h" "10.0.0.1 STREAM h" "172.20.0.1 STREAM h" \
  "169.254.1.1 STREAM h" "224.0.0.1 STREAM h" "0.0.0.0 STREAM h" ;;
ahostsv6) printf '%s\n' "2606:50c0:8000::154 STREAM h" "::1 STREAM h" "fe80::1 STREAM h" "fd00::1 STREAM h" "ff02::1 STREAM h" ;;
esac
STUB
cat >"$work/bin/nft" <<STUB
#!/bin/sh
echo "\$*" >>"$work/nft.log"
STUB
chmod +x "$work/bin/getent" "$work/bin/nft"
# The Nix wrapper prepends the hosts array; the test does the same.
run_refresh() { bash -c 'hosts=(api.github.com en.wikipedia.org); source "$1"' _ "$script"; }

PATH="$work/bin:$PATH" run_refresh >"$work/out" 2>&1
grep -q 'egress4 { 140.82.112.5,4.237.22.34 }' "$work/nft.log"
grep -q 'egress6 { 2606:50c0:8000::154 }' "$work/nft.log"
[[ $(grep -c 'add element' "$work/nft.log") == 2 ]]
# Exactly the two public IPv4 and one public IPv6 address, nothing else.
elements=$(sed -n 's/.*{ \(.*\) }/\1/p' "$work/nft.log" | tr ',' '\n' | sort | tr '\n' ' ')
[[ $elements == "140.82.112.5 2606:50c0:8000::154 4.237.22.34 " ]] || {
  echo "unexpected allow-set contents: $elements" >&2
  exit 1
}

# No getent at all: a hard failure, never "zero addresses". The restricted PATH
# carries only the tools the script needs, so the failure is the tool check.
rm "$work/bin/getent"
mkdir "$work/min"
for tool in bash env awk sort head; do
  ln -s "$(command -v "$tool")" "$work/min/$tool"
done
ln -sf "$work/bin/nft" "$work/min/nft"
out=$(PATH="$work/min" run_refresh 2>&1) && {
  echo "refresh must fail when getent is missing" >&2
  exit 1
}
[[ $out == *"required tool getent is missing"* ]]
