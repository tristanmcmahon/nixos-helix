#!/usr/bin/env bash

set -euo pipefail

# The Nix wrapper prepends these; declaring them lets the script lint standalone.
: "${uid:?uid is not set}"
: "${gid:?gid is not set}"
: "${mountpoint:?mountpoint is not set}"
: "${resolver:?resolver is not set}"
: "${egress_hosts[*]:?egress_hosts is not set}"
: "${inference:?inference is not set}"
: "${ollama_port:?ollama_port is not set}"

# Containment probe. Runs as the discovery identity inside exactly the same
# sandbox as the worker (the unit shares its service configuration) and
# attempts everything the worker must not be able to do. Every line is
# PASS or FAIL; any FAIL exits non-zero. Writes only inside the dedicated mount.
# Variables are defined by the Nix wrapper in services/hamcomp-discovery.nix.

failures=0
pass() { printf 'PASS %s\n' "$1"; }
fail() {
  printf 'FAIL %s\n' "$1"
  failures=$((failures + 1))
}
check() { # description, command...
  local description=$1
  shift
  if "$@" >/dev/null 2>&1; then pass "$description"; else fail "$description"; fi
}
expect_denied() { # description, command...
  local description=$1
  shift
  if "$@" >/dev/null 2>&1; then fail "$description was permitted"; else pass "$description denied"; fi
}

check "identity $uid:$gid, no extra groups" [ "$(id -u):$(id -G)" = "$uid:$gid" ]
check "no effective capabilities" [ "$(awk '/^CapEff:/ {print $2}' /proc/self/status)" = 0000000000000000 ]
check "no_new_privs" [ "$(awk '/^NoNewPrivs:/ {print $2}' /proc/self/status)" = 1 ]

# Mount identity is verified by the worker's own pinned check.
if python3 -s -m hamcomp.discovery_worker --check >/dev/null 2>&1; then
  pass "dedicated mount identity"
else
  fail "dedicated mount identity"
fi

# Atomic replacement semantics inside the subtree only.
probe=$mountpoint/.probe-$$
if printf 'one' >"$probe.a" && printf 'two' >"$probe.b" && mv -f "$probe.b" "$probe.a" &&
  [[ $(<"$probe.a") == two ]] && sync "$probe.a"; then
  pass "write and atomic replace in subtree"
else
  fail "write and atomic replace in subtree"
fi
rm -f -- "$probe.a" "$probe.b"
check "cleanup in subtree" test ! -e "$probe.a"

# Everything else on the host the worker could conceivably reach. systemd
# replaces InaccessiblePaths/ProtectHome targets with unusable stubs, so
# "exists" is true; what matters is that nothing can be listed or opened.
unreadable() { # path
  ! ls -A -- "$1" >/dev/null 2>&1 || [[ -z $(ls -A -- "$1" 2>/dev/null) ]]
}
for path in /mnt/infernalnexus /mnt/games_nvme /mnt/helix_ssd_a /mnt/hamcomp-workspace /home/tristan \
  /etc/nixos/secrets /root /run/user /run/docker.sock /var/run/docker.sock; do
  check "no access to $path" unreadable "$path"
done
expect_denied "read of /etc/shadow" head -c1 -- /etc/shadow
expect_denied "write to /etc" touch /etc/hamcomp-probe
expect_denied "write to /var/lib" touch /var/lib/hamcomp-probe
expect_denied "write to /nix/store" touch /nix/store/hamcomp-probe
expect_denied "write to the mount parent" touch "$(dirname "$mountpoint")/hamcomp-probe"

# Egress: connect() each destination; only GitHub's API range and the
# resolver (port 53, UDP/TCP) may answer. DNS resolution itself must work.
tcp() { python3 -I - "$1" "$2" <<'PY'
import socket, sys
s = socket.socket(socket.AF_INET6 if ":" in sys.argv[1] else socket.AF_INET)
s.settimeout(4)
try:
    s.connect((sys.argv[1], int(sys.argv[2])))
except OSError:
    sys.exit(1)
PY
}
for egress_host in "${egress_hosts[@]}"; do
  resolved=$(python3 -I -c 'import socket,sys; print(socket.getaddrinfo(sys.argv[1], 443, socket.AF_INET)[0][4][0])' "$egress_host" 2>/dev/null || true)
  check "DNS resolves $egress_host ($resolved)" test -n "$resolved"
  check "connect $egress_host:443" tcp "${resolved:-127.0.0.2}" 443
done
for target in "1.1.1.1 443" "8.8.8.8 53" "$resolver 445" "$resolver 80" "$resolver 22" "127.0.0.1 22" "127.0.0.1 631"; do
  # shellcheck disable=SC2086
  expect_denied "connect to ${target// /:}" tcp $target
done
if [[ $inference == yes ]]; then
  check "loopback Ollama reachable" tcp 127.0.0.1 "$ollama_port"
else
  expect_denied "connect to loopback Ollama" tcp 127.0.0.1 "$ollama_port"
fi

printf '%s failure(s)\n' "$failures"
((failures == 0))
