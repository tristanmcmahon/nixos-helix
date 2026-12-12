#!/usr/bin/env bash

# Root-only diagnostic: what can the dedicated hamcomp-discovery SMB account
# actually reach on Infernalnexus? Mounts every probe path READ-ONLY with the
# existing credentials file (never printed), records the real mount error for
# each failure, and lists/reads where it mounts. The only write is a probe file
# inside the account's own designated subtree. Safe to repeat.
#
#   sudo ./scripts/hamcomp-nas-access-matrix.sh [logfile]
set -uo pipefail

host=192.168.1.8
credentials=/etc/nixos/secrets/hamcomp-discovery-smb
own=nas1/data/hamcomp/autonomy/discovery
log=${1:-/tmp/hamcomp-nas-access-matrix.log}

[[ $(id -u) == 0 ]] || {
  printf 'Run as root: sudo %s\n' "$0" >&2
  exit 2
}
: >"$log"
chmod 0644 "$log"
say() { printf '%s\n' "$*" | tee -a "$log"; }

[[ -f $credentials && ! -L $credentials && $(stat -c '%U:%a' "$credentials") == root:600 ]] || {
  say "FATAL credentials file missing or not root:0600"
  exit 1
}
grep -q '^username=hamcomp-discovery$' "$credentials" || {
  say "FATAL credentials are not for the dedicated account"
  exit 1
}
say "== hamcomp NAS access matrix $(date -Is) (credentials not shown)"

scratch=$(mktemp -d)
trap 'umount "$scratch/m" 2>/dev/null || true; rmdir "$scratch/m" "$scratch" 2>/dev/null || true' EXIT
mkdir "$scratch/m"
options="credentials=$credentials,vers=2.0,sec=ntlmssp,nosuid,nodev,noexec,uid=0,gid=0"

try_mount() { # unc-path mode -> sets mount_error
  local err
  err=$(mount -t cifs -o "$2,$options" "//$host/$1" "$scratch/m" 2>&1) && return 0
  mount_error=$(printf '%s' "$err" | tr '\n' ' ')
  mount_error="$mount_error | kernel: $(dmesg 2>/dev/null | grep -i cifs | tail -n 2 | tr '\n' ' ')"
  return 1
}

leaks=0
check() { # label unc expectation(allow|deny)
  local label=$1 unc=$2 expect=$3 listed readable entries first
  if ! try_mount "$unc" ro; then
    if [[ $expect == deny ]]; then
      say "PASS  $label: not mountable ($mount_error)"
    else
      say "FAIL  $label: expected access but mount failed: $mount_error"
      leaks=$((leaks + 100))
    fi
    return
  fi
  if listed=$(ls -A -- "$scratch/m" 2>&1); then entries=$(printf '%s\n' "$listed" | grep -c . || true); else entries=-1; fi
  first=$(find "$scratch/m" -maxdepth 2 -type f -size +0 -print -quit 2>/dev/null || true)
  readable=no
  [[ -n $first ]] && head -c1 -- "$first" >/dev/null 2>&1 && readable=yes
  umount "$scratch/m"
  if [[ $expect == allow ]]; then
    say "INFO  $label: mounted ro; entries=$entries file-readable=$readable"
  elif ((entries > 0)) || [[ $readable == yes ]]; then
    say "LEAK  $label: mounted ro; entries=$entries file-readable=$readable  <-- should be unreadable"
    leaks=$((leaks + 1))
  else
    say "PASS  $label: mounted but empty/unlistable (entries=$entries)"
  fi
}

say "-- positive: own subtree"
if try_mount "$own" rw; then
  probe="$scratch/m/.matrix-probe-$$"
  if printf one >"$probe.a" && printf two >"$probe.b" && mv -f "$probe.b" "$probe.a" &&
    [[ $(<"$probe.a") == two ]] && rm -f -- "$probe.a"; then
    say "PASS  own subtree: create, atomic replace, read, delete"
  else
    say "FAIL  own subtree: mounted but write/replace failed"
    rm -f -- "$probe.a" "$probe.b"
    leaks=$((leaks + 100))
  fi
  umount "$scratch/m"
else
  say "FAIL  own subtree //$host/$own: mount error: $mount_error"
  leaks=$((leaks + 100))
fi

say "-- negative: everything else must be unreadable to this account"
check "nas1 root" nas1 deny
check "nas1/data" nas1/data deny
check "nas1/data/hamcomp" nas1/data/hamcomp deny
check "nas1/data/hamcomp/autonomy" nas1/data/hamcomp/autonomy deny
check "nas1/data/media" nas1/data/media deny
check "nas1/data/backups" nas1/data/backups deny
check "nas1/data/appdata" nas1/data/appdata deny
check "nas1/data/downloads" nas1/data/downloads deny
check "nas1/roms (ROM library)" nas1/roms deny
check "nas1/Emulation" nas1/Emulation deny
check "nas1/archive" nas1/archive deny
check "nas1/tristan" nas1/tristan deny
check "nas1/hamFence" nas1/hamFence deny
check "roms share" roms deny

say "== leaks=$((leaks % 100)) failures=$((leaks / 100))  (log: $log)"
((leaks == 0))
