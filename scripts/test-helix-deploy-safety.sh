#!/usr/bin/env bash
# Adversarial fixtures for the hardening added to helix-deploy-isolated.sh
# (GitHub issue #167): capacity preflight, verified rollback, the effective
# boot default check and journal-based interrupted-transaction discovery.
#
# The script's own main() is never invoked here -- that would need a real
# git remote matching the hardcoded origin allow-list, a real build and
# real sudo. Instead this sources the file (its functions are pure and
# parameterised; main only runs when the file is executed, not sourced) and
# drives each function directly, with mocked commands on PATH where the
# real tool would need root, a real filesystem at capacity, or a real ESP.
# This exercises the actual functions the installed command runs, not a
# reimplementation of them.
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
script="$repo_root/scripts/helix-deploy-isolated.sh"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

# shellcheck source=scripts/helix-deploy-isolated.sh
source "$script"

mock_bin="$scratch/bin"
mkdir -p "$mock_bin"
export PATH="$mock_bin:$PATH"

reset_mocks() {
  rm -rf -- "$mock_bin"
  mkdir -p "$mock_bin"
}
mock() {
  local name=$1
  cat > "$mock_bin/$name"
  chmod +x "$mock_bin/$name"
}

# --- capacity preflight: success case -------------------------------------
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
case $out in
  avail) echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
  target) echo /mocked ;;
esac
MOCK
preflight_capacity

# --- capacity preflight: low bytes on root must refuse, before any build -
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
case $out in
  avail) [[ $path == / ]] && echo 1000000 || echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
  target) echo /mocked ;;
esac
MOCK
if preflight_capacity 2>/tmp/helix-test-capacity-err; then
  printf 'Low root bytes unexpectedly passed the capacity preflight.\n' >&2
  exit 1
fi
grep -Fq 'below the' /tmp/helix-test-capacity-err
rm -f /tmp/helix-test-capacity-err

# --- capacity preflight: low inodes must also refuse ----------------------
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
case $out in
  avail) echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) [[ $path == /nix/store ]] && echo 10 || echo 500000 ;;
  target) echo /mocked ;;
esac
MOCK
if preflight_capacity 2>/tmp/helix-test-capacity-err; then
  printf 'Low Nix store inodes unexpectedly passed the capacity preflight.\n' >&2
  exit 1
fi
grep -Fq 'free inodes' /tmp/helix-test-capacity-err
rm -f /tmp/helix-test-capacity-err

# --- capacity preflight: $HOME on its own filesystem is actually checked --
# (every scenario above reports the same target for / and $HOME, so the
# dedicated $HOME branch in preflight_capacity would never otherwise run.)
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; --output=iavail) out=iavail ;; --output=target) out=target ;; esac; done
path=${*: -1}
case $out in
  avail) [[ $path == "$HOME" ]] && echo 1000 || echo 20000000000 ;;
  itotal) echo 1000000 ;;
  iavail) echo 500000 ;;
  target) [[ $path == "$HOME" ]] && echo /mocked-home || echo /mocked-root ;;
esac
MOCK
if preflight_capacity 2>/tmp/helix-test-capacity-err; then
  printf 'Low home bytes on a distinct filesystem unexpectedly passed the capacity preflight.\n' >&2
  exit 1
fi
grep -Fq 'home has' /tmp/helix-test-capacity-err
rm -f /tmp/helix-test-capacity-err

# --- capacity: a filesystem with no inode accounting (e.g. FAT32) is
# skipped, not failed -- preflight_capacity itself asks for 0 inodes on the
# ESP, so this calls check_capacity directly with a nonzero floor to prove
# the itotal==0 case is actually handled, not just unreachable in practice.
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
for a in "$@"; do case $a in --output=avail) out=avail ;; --output=itotal) out=itotal ;; esac; done
case $out in
  avail) echo 300000000 ;;
  itotal) echo 0 ;;
esac
MOCK
check_capacity /boot 268435456 10000 'the ESP'

# --- capacity preflight: an unmeasurable filesystem fails closed ---------
reset_mocks
mock df <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
if preflight_capacity 2>/tmp/helix-test-capacity-err; then
  printf 'An unmeasurable filesystem unexpectedly passed the capacity preflight.\n' >&2
  exit 1
fi
grep -Fq 'could not measure' /tmp/helix-test-capacity-err
rm -f /tmp/helix-test-capacity-err

# --- effective boot default: matches the candidate ------------------------
reset_mocks
mock sudo <<'MOCK'
#!/usr/bin/env bash
shift # drop -n
[[ $1 == bootctl && $2 == status ]] || exit 2
cat <<'EOF'
Default Boot Loader Entry:
    title: NixOS
   source: /boot/loader/entries/nixos-generation-1.conf
  options: init=/nix/store/abc-nixos-system/init
EOF
MOCK
check_effective_default /nix/store/abc-nixos-system

# --- effective boot default: the documented collision (named profile) ----
reset_mocks
mock sudo <<'MOCK'
#!/usr/bin/env bash
shift
[[ $1 == bootctl && $2 == status ]] || exit 2
cat <<'EOF'
Default Boot Loader Entry:
    title: NixOS [helix-candidate-2611]
   source: /boot/loader/entries/nixos-helix-candidate-2611-generation-1.conf
  options: init=/nix/store/other-closure/init
EOF
MOCK
if check_effective_default /nix/store/abc-nixos-system 2>/tmp/helix-test-default-err; then
  printf 'The documented default-selection collision unexpectedly passed.\n' >&2
  exit 1
fi
grep -Fq 'default-selection collision' /tmp/helix-test-default-err
rm -f /tmp/helix-test-default-err

# --- effective boot default: bootctl itself unavailable -------------------
reset_mocks
mock sudo <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
if check_effective_default /nix/store/abc-nixos-system 2>/tmp/helix-test-default-err; then
  printf 'An unavailable bootctl unexpectedly passed the default check.\n' >&2
  exit 1
fi
grep -Fq 'Could not query bootctl' /tmp/helix-test-default-err
rm -f /tmp/helix-test-default-err

# --- verified rollback: nix-env and switch both succeed and are confirmed -
reset_mocks
mkdir -p "$scratch/previous/sw/bin" "$scratch/previous/bin"
cat > "$scratch/previous/sw/bin/helix-health" <<'MOCK'
#!/usr/bin/env bash
[[ $1 == --check ]]
exit 0
MOCK
chmod +x "$scratch/previous/sw/bin/helix-health"
cat > "$scratch/previous/bin/switch-to-configuration" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous/bin/switch-to-configuration"
mock sudo <<'MOCK'
#!/usr/bin/env bash
shift
[[ $1 == nix-env ]] && exit 0
"$@"
MOCK
mock readlink <<MOCK
#!/usr/bin/env bash
case "\$*" in
  '-e /run/current-system'|'-e /nix/var/nix/profiles/system') printf '%s\n' '$scratch/previous' ;;
  *) command readlink "\$@" ;;
esac
MOCK
if ! verified_rollback_restore "$scratch/previous" "$scratch/previous-profile" 2>/tmp/helix-test-rollback-out; then
  printf 'A clean rollback was unexpectedly reported as unverified.\n' >&2
  cat /tmp/helix-test-rollback-out >&2
  exit 1
fi
grep -Fq 'Rollback verified' /tmp/helix-test-rollback-out
rm -f /tmp/helix-test-rollback-out

# --- verified rollback: switch-to-configuration fails -> recovery_required
reset_mocks
mkdir -p "$scratch/previous2/sw/bin" "$scratch/previous2/bin"
cat > "$scratch/previous2/sw/bin/helix-health" <<'MOCK'
#!/usr/bin/env bash
exit 0
MOCK
chmod +x "$scratch/previous2/sw/bin/helix-health"
cat > "$scratch/previous2/bin/switch-to-configuration" <<'MOCK'
#!/usr/bin/env bash
exit 1
MOCK
chmod +x "$scratch/previous2/bin/switch-to-configuration"
mock sudo <<'MOCK'
#!/usr/bin/env bash
shift
[[ $1 == nix-env ]] && exit 0
"$@"
MOCK
if verified_rollback_restore "$scratch/previous2" "$scratch/previous2-profile" 2>/tmp/helix-test-rollback-out; then
  printf 'A failed switch-to-configuration during rollback was unexpectedly verified.\n' >&2
  exit 1
fi
grep -Fq 'could not be verified' /tmp/helix-test-rollback-out
rm -f /tmp/helix-test-rollback-out

# --- verified rollback: expired sudo credential (sudo -n fails outright) -
reset_mocks
mock sudo <<'MOCK'
#!/usr/bin/env bash
[[ $1 == -n ]] && exit 1
MOCK
if verified_rollback_restore "/nix/store/does-not-matter" "/nix/store/does-not-matter-profile" \
  2>/tmp/helix-test-rollback-out; then
  printf 'An expired sudo credential during rollback was unexpectedly verified.\n' >&2
  exit 1
fi
grep -Fq 'could not be verified' /tmp/helix-test-rollback-out
rm -f /tmp/helix-test-rollback-out

# --- journal: interrupted/non-terminal transactions are discoverable -----
journal_tmp=$(mktemp)
[[ $(journal_last_outcome "$journal_tmp") == '' ]]
journal_is_resolved "$(journal_last_outcome "$journal_tmp")"
rm -f "$journal_tmp"
journal_tmp=$(mktemp)
journal_write "$journal_tmp" commit123 /nix/store/cand /nix/store/prev /nix/store/prev-profile switch started
if journal_is_resolved "$(journal_last_outcome "$journal_tmp")"; then
  printf 'A dangling non-terminal journal line was unexpectedly treated as resolved.\n' >&2
  exit 1
fi
journal_write "$journal_tmp" commit123 /nix/store/cand /nix/store/prev /nix/store/prev-profile exit verified_rollback
journal_is_resolved "$(journal_last_outcome "$journal_tmp")"
rm -f "$journal_tmp"

# --- structural guard: main() must record "started" before the first
# mutating activation command, not only at exit -- otherwise a SIGKILL
# during activation (the EXIT trap never runs) leaves no new journal line
# at all, and the next invocation would see only the prior run's resolved
# outcome and proceed as if nothing happened.
started_line=$(grep -n 'journal_write .* switch started$' "$script" | head -n1 | cut -d: -f1)
test_activate_line=$(grep -n 'switch-to-configuration" test$' "$script" | head -n1 | cut -d: -f1)
[[ -n $started_line && -n $test_activate_line && $started_line -lt $test_activate_line ]] || {
  printf 'The "switch started" journal entry is missing or not written before test-activation.\n' >&2
  exit 1
}

printf 'Deployment safety fixtures passed.\n'
