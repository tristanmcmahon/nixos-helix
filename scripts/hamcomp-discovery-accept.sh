#!/usr/bin/env bash

set -euo pipefail

# The Nix wrapper prepends these; declaring them lets the script lint standalone.
: "${freeze:?freeze is not set}"
: "${credentials:?credentials is not set}"
: "${marker:?marker is not set}"
: "${mountpoint:?mountpoint is not set}"
: "${worker:?worker is not set}"
: "${nas_host:?nas_host is not set}"
: "${own_subtree:?own_subtree is not set}"
: "${gate:?gate is not set}"
: "${inference:?inference is not set}"
: "${siblings[*]:?siblings is not set}"

# Attended host acceptance for the hamComp discovery worker. Run as root, once,
# after the owner has provisioned the NAS account (docs/hamcomp-discovery.md).
# It proves containment, then installs the qualification marker as the host
# authority. It never edits configuration, enables the timer, or touches any
# NAS path outside the dedicated subtree except read-only denial probes.
# Variables are defined by the Nix wrapper in services/hamcomp-discovery.nix.

[[ $(id -u) == 0 ]] || {
  printf 'Run as root: sudo hamcomp-discovery-accept\n' >&2
  exit 2
}
[[ $# -eq 0 ]] || {
  printf 'Usage: hamcomp-discovery-accept (no arguments)\n' >&2
  exit 2
}

step() { printf '\n== %s\n' "$1"; }
die() {
  printf 'ACCEPTANCE FAILED: %s\nNo marker was installed.\n' "$1" >&2
  exit 1
}

step "1. Host authority files"
[[ ! -e $freeze ]] || die "change freeze is active"
[[ -f $credentials && ! -L $credentials ]] || die "missing $credentials"
[[ $(stat -c '%u:%a' "$credentials") == 0:600 ]] || die "$credentials must be root:root 0600"
[[ $(grep -c '^' "$credentials") -le 4 ]] || die "unexpected credentials file shape"
grep -q '^username=hamcomp-discovery$' "$credentials" || die "credentials must be for the dedicated account"
install -d -m 0755 -o root -g root "$(dirname "$marker")"
rm -f -- "$marker" # re-acceptance always starts unqualified

step "2. Egress containment"
systemctl restart hamcomp-discovery-egress.service
nft list table inet hamcomp_discovery >/dev/null || die "egress table not loaded"

step "3. Server-side containment of sibling NAS data"
# Mount siblings read-only with the worker's own credentials; each must be
# unreadable. A mount failure is also a pass: the account cannot reach it.
scratch=$(mktemp -d)
trap 'umount "$scratch/m" 2>/dev/null || true; rmdir "$scratch/m" "$scratch" 2>/dev/null || true' EXIT
mkdir "$scratch/m"
mount_ro() { # UNC path
  mount -t cifs -o "ro,credentials=$credentials,vers=2.0,sec=ntlmssp,nosuid,nodev,noexec,uid=0,gid=0" \
    "//$nas_host/$1" "$scratch/m"
}
# Positive control: without it a missing helper or bad credentials would make
# every sibling look "denied".
mount_ro "${own_subtree}" 2>/dev/null || die "the dedicated account cannot mount its own subtree (check DSM account, ACL and credentials)"
umount "$scratch/m"
for sibling in "${siblings[@]}"; do
  if mount -t cifs -o "ro,credentials=$credentials,vers=2.0,sec=ntlmssp,nosuid,nodev,noexec,uid=0,gid=0" \
    "//$nas_host/$sibling" "$scratch/m" 2>/dev/null; then
    if ls -- "$scratch/m" >/dev/null 2>&1 && [[ -n $(ls -A -- "$scratch/m" 2>/dev/null) ]]; then
      umount "$scratch/m"
      die "dedicated account can list //$nas_host/$sibling"
    fi
    umount "$scratch/m"
  fi
  printf 'PASS //%s/%s unreadable\n' "$nas_host" "$sibling"
done

step "4. Sandboxed containment probe as the service identity"
systemctl start --wait hamcomp-discovery-probe.service || {
  journalctl -u hamcomp-discovery-probe.service -n 60 --no-pager >&2 || true
  die "containment probe failed (see journal above)"
}
journalctl -u hamcomp-discovery-probe.service -n 60 -o cat --no-pager | grep -E '^(PASS|FAIL)' || true

# The gate must stay strict for unattended ticks (a busy desktop defers them),
# but an attended acceptance should wait for a quiet moment rather than fail on
# one. Patience is bounded; if the host never quiets down, acceptance fails
# closed and installs nothing.
wait_attempts=12
wait_seconds=30

step "5. Admission gate (every check except the marker)"
gate_mode=pre-acceptance
[[ $inference == yes ]] && gate_mode=pre-acceptance-inference
for ((attempt = 1; attempt <= wait_attempts; attempt++)); do
  if "$gate" "$gate_mode"; then
    break
  fi
  ((attempt < wait_attempts)) || die "the host was never idle enough in $((wait_attempts * wait_seconds / 60)) minutes; close games and retry"
  printf 'host busy (attempt %s/%s); waiting %ss\n' "$attempt" "$wait_attempts" "$wait_seconds"
  sleep "$wait_seconds"
done

step "6. Install the qualification marker"
temporary=$(mktemp "$(dirname "$marker")/.marker.XXXXXX")
printf '%s' "$worker" >"$temporary"
chmod 0644 "$temporary"
mv -f -- "$temporary" "$marker"
printf 'Marker installed for %s\n' "$worker"

step "7. Attended tick through the real unit"
catalogue=$mountpoint/catalogue.json
fresh_catalogue() {
  python3 -I - "$catalogue" <<'PY'
import json, sys
from datetime import datetime, timezone
data = json.load(open(sys.argv[1]))
assert data["schema"] == 1 and data["candidates"] and data["last_success"]
age = (datetime.now(timezone.utc) - datetime.fromisoformat(data["last_success"])).total_seconds()
assert 0 <= age < 600, f"catalogue is {age:.0f}s old"
print("catalogue ok:", len(data["candidates"]), "candidates; age", f"{age:.0f}s")
PY
}
accepted=false
for ((attempt = 1; attempt <= wait_attempts; attempt++)); do
  if ! systemctl start --wait hamcomp-discovery.service; then
    journalctl -u hamcomp-discovery.service -n 40 --no-pager >&2 || true
    rm -f -- "$marker"
    die "attended tick failed; marker removed"
  fi
  if fresh_catalogue 2>/dev/null; then
    accepted=true
    fresh_catalogue
    break
  fi
  # A skipped condition is a success to systemd; say why and try again shortly.
  journalctl -u hamcomp-discovery.service -n 3 -o cat --no-pager | grep -E "gate: skipped" | tail -n 1 || true
  printf 'tick was skipped by the gate (attempt %s/%s); waiting %ss\n' "$attempt" "$wait_attempts" "$wait_seconds"
  sleep "$wait_seconds"
done
$accepted || {
  rm -f -- "$marker"
  die "the attended tick never ran (gate kept skipping); marker removed"
}

printf '\nAccepted: the qualification marker is installed for this closure.\n'
printf 'Stop at any time: sudo touch %s   (or systemctl stop/disable the timer).\n' "$freeze"
