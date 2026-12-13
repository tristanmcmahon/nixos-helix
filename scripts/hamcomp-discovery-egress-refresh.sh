#!/usr/bin/env bash

# Root, from the Nix store, before each discovery start: replace the egress
# allow-sets with the public addresses the API host resolves to right now.
# Private, loopback, link-local and multicast answers are discarded so a
# poisoned or rebinding DNS answer can never open the LAN (including the NAS)
# to the worker. Empty result = nothing allowed = the worker defers.
set -euo pipefail

: "${hosts[*]:?hosts is not set}"

# A missing resolver tool must fail loudly, not look like "GitHub has no addresses".
for tool in getent nft awk sort; do
  command -v "$tool" >/dev/null || {
    printf 'egress refresh: required tool %s is missing\n' "$tool" >&2
    exit 1
  }
done

private4='^(0\.|10\.|127\.|169\.254\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.|22[4-9]\.|2[3-5][0-9]\.)'
private6='^(::|::1|fe[89ab]|f[cd]|ff)'

collect() { # family-flag -> addresses of every egress host
  local name
  for name in "${hosts[@]}"; do
    { getent "$1" "$name" || true; } | awk '{print $1}' | sort -u | head -n 16
  done | sort -u
}

mapfile -t v4 < <(collect ahostsv4)
mapfile -t v6 < <(collect ahostsv6)

good4=()
for a in "${v4[@]}"; do
  [[ $a =~ ^[0-9]+(\.[0-9]+){3}$ && ! $a =~ $private4 ]] && good4+=("$a")
done
good6=()
for a in "${v6[@]}"; do
  [[ $a =~ ^[0-9a-f:]+$ && $a == *:* && ! ${a,,} =~ $private6 ]] && good6+=("$a")
done

nft flush set inet hamcomp_discovery egress4
nft flush set inet hamcomp_discovery egress6
if ((${#good4[@]})); then
  nft add element inet hamcomp_discovery egress4 "{ $(IFS=,; printf '%s' "${good4[*]}") }"
fi
if ((${#good6[@]})); then
  nft add element inet hamcomp_discovery egress6 "{ $(IFS=,; printf '%s' "${good6[*]}") }"
fi
printf 'egress allow-set for %s: %s IPv4, %s IPv6\n' "${hosts[*]}" "${#good4[@]}" "${#good6[@]}"
