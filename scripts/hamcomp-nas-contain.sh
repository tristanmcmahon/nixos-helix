#!/usr/bin/env bash

# Runs ON Infernalnexus (DSM). Confines the dedicated hamcomp-discovery SMB
# account to its own subtree by adding narrow, account-specific DENY entries.
# Nothing else changes: no entry for any other user is edited or removed, no
# data is touched, nothing is recursive, and nothing is enforced down a tree.
#
# Why this is needed: every directory under nas1 carries an inherited
# "everyone: allow rwxpd" entry, and nas1 skips share permissions, so any DSM
# account (including this one) can read and write all of nas1.
#
#   apply     add the denies this user may add (run once as the owner, then
#             once under sudo for root-owned directories)
#   status    show which targets are protected
#   rollback  delete exactly the entries this script added
#
# Targets (all for user hamcomp-discovery):
#   * every existing child directory of nas1 and of nas1/data (except the
#     designated hamcomp tree): full deny, this folder only. Linux needs search
#     permission on each path component, so this seals everything beneath.
#   * loose files directly in nas1 and nas1/data: full deny on the file.
#   * nas1 and nas1/data themselves: deny list, write, create and delete (not
#     traverse or attribute reads), inheritable, so the account cannot list or
#     write there and any directory or file created there later starts denied.
#   * nas1/data/hamcomp and .../autonomy: the same, this folder only.
# The account's own explicit allows (traverse on the parents, read/write on
# .../autonomy/discovery) sit above these entries and are untouched.
set -uo pipefail

account=hamcomp-discovery
acl=/usr/syno/bin/synoacltool
nas1=/volume1/nas1
data=$nas1/data
own=$data/hamcomp
all=rwxpdDaARWcCo
# Parents must stay traversable AND stat-able: an SMB prefix mount reads
# attributes along the path, so only list/write/create/delete are denied there.
parent_deny=rw-pdD-------
backup_dir=$own/autonomy/acl-backups
mode=${1:-}
case $mode in apply | status | rollback) ;; *)
  printf 'Usage: %s apply|status|rollback\n' "$0" >&2
  exit 2
  ;;
esac

targets=() # "path|perms|flags"
add_target() { targets+=("$1|$2|$3"); }
add_target "$nas1" "$parent_deny" "fd--"
add_target "$data" "$parent_deny" "fd--"
add_target "$own" "$parent_deny" "----"
add_target "$own/autonomy" "$parent_deny" "----"
while IFS= read -r -d '' path; do
  [[ $path == "$data" || $path == "$own" ]] && continue
  add_target "$path" "$all" "----"
done < <(find "$nas1" "$data" -mindepth 1 -maxdepth 1 \( -type d -o -type f \) -print0 2>/dev/null | sort -zu)

entry_text() { printf 'user:%s:deny:%s:%s' "$account" "$2" "$3"; }
# Our deny entry at level 0, whatever its permissions: prints "index perms flags".
current_entry() {
  "$acl" -get "$1" 2>/dev/null | sed -n "s/^[[:space:]]*\[\([0-9]*\)\] user:$account:deny:\([^:]*\):\([^ ]*\) (level:0)\$/\1 \2 \3/p" | head -n 1
}

timestamp=$(date +%Y%m%d-%H%M%S)
backup=$backup_dir/$timestamp.txt
applied=0 present=0 needs_root=0 failed=0

if [[ $mode == apply ]]; then
  mkdir -p "$backup_dir" 2>/dev/null || true
  printf 'hamcomp NAS containment %s by %s\n' "$timestamp" "$(id -un)" >"$backup" 2>/dev/null || backup=/dev/null
fi

for target in "${targets[@]}"; do
  IFS='|' read -r path perms flags <<<"$target"
  read -r index have_perms have_flags <<<"$(current_entry "$path")"
  exact=false
  [[ -n ${index:-} && $have_perms == "$perms" && $have_flags == "$flags" ]] && exact=true
  case $mode in
  status)
    if $exact; then printf 'PROTECTED  %s\n' "$path"; elif [[ -n ${index:-} ]]; then printf 'STALE      %s (%s %s)\n' "$path" "$have_perms" "$have_flags"; else printf 'OPEN       %s\n' "$path"; fi
    ;;
  rollback)
    if [[ -n ${index:-} ]]; then
      "$acl" -del "$path" "$index" && printf 'removed    %s\n' "$path" || printf 'FAILED     %s\n' "$path"
    fi
    ;;
  apply)
    if $exact; then
      present=$((present + 1))
      continue
    fi
    {
      printf '### %s\n' "$path"
      "$acl" -get "$path" 2>&1
    } >>"$backup" 2>/dev/null
    if [[ -n ${index:-} ]]; then
      output=$("$acl" -replace "$path" "$index" "$(entry_text "$path" "$perms" "$flags")" 2>&1) && verb=replaced
    else
      output=$("$acl" -add "$path" "$(entry_text "$path" "$perms" "$flags")" 2>&1) && verb=added
    fi
    status=$?
    if ((status == 0)); then
      read -r _ now_perms now_flags <<<"$(current_entry "$path")"
      if [[ $now_perms == "$perms" && $now_flags == "$flags" ]]; then
        applied=$((applied + 1))
        printf '%-10s %s\n' "$verb" "$path"
      else
        failed=$((failed + 1))
        printf 'UNVERIFIED %s (entry not as intended after change)\n' "$path"
      fi
    elif [[ $(id -u) != 0 ]]; then
      needs_root=$((needs_root + 1))
      printf 'needs-root %s\n' "$path"
    else
      failed=$((failed + 1))
      printf 'FAILED     %s: %s\n' "$path" "$output"
    fi
    ;;
  esac
done

if [[ $mode == apply ]]; then
  printf '== applied=%s already-present=%s needs-root=%s failed=%s (backup: %s)\n' \
    "$applied" "$present" "$needs_root" "$failed" "$backup"
  ((failed == 0)) && { ((needs_root == 0)) || exit 3; }
fi
