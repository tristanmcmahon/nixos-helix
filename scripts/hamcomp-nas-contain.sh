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
#   * nas1 and nas1/data themselves: deny everything EXCEPT traverse, inheritable,
#     so the account cannot list or write there and any directory or file
#     created there later starts out denied too.
#   * nas1/data/hamcomp and .../autonomy: deny list/write, keep traverse.
# The account's own explicit allows (traverse on the parents, read/write on
# .../autonomy/discovery) sit above these entries and are untouched.
set -uo pipefail

account=hamcomp-discovery
acl=/usr/syno/bin/synoacltool
nas1=/volume1/nas1
data=$nas1/data
own=$data/hamcomp
all=rwxpdDaARWcCo
no_traverse=rw-pdDaARWcCo
backup_dir=$own/autonomy/acl-backups
mode=${1:-}
case $mode in apply | status | rollback) ;; *)
  printf 'Usage: %s apply|status|rollback\n' "$0" >&2
  exit 2
  ;;
esac

targets=() # "path|perms|flags"
add_target() { targets+=("$1|$2|$3"); }
add_target "$nas1" "$no_traverse" "fd--"
add_target "$data" "$no_traverse" "fd--"
add_target "$own" "$no_traverse" "----"
add_target "$own/autonomy" "$no_traverse" "----"
while IFS= read -r -d '' path; do
  [[ $path == "$data" || $path == "$own" ]] && continue
  add_target "$path" "$all" "----"
done < <(find "$nas1" "$data" -mindepth 1 -maxdepth 1 \( -type d -o -type f \) -print0 2>/dev/null | sort -zu)

entry_text() { printf 'user:%s:deny:%s:%s' "$account" "$2" "$3"; }
find_index() { # path perms flags -> index of our entry, or empty
  "$acl" -get "$1" 2>/dev/null | sed -n "s/^[[:space:]]*\[\([0-9]*\)\] $(entry_text "$1" "$2" "$3" | sed 's/[][\.*^$/]/\\&/g') (level:0)$/\1/p" | head -n 1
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
  index=$(find_index "$path" "$perms" "$flags")
  case $mode in
  status)
    if [[ -n $index ]]; then printf 'PROTECTED  %s\n' "$path"; else printf 'OPEN       %s\n' "$path"; fi
    ;;
  rollback)
    if [[ -n $index ]]; then
      "$acl" -del "$path" "$index" && printf 'removed    %s\n' "$path" || printf 'FAILED     %s\n' "$path"
    fi
    ;;
  apply)
    if [[ -n $index ]]; then
      present=$((present + 1))
      continue
    fi
    {
      printf '### %s\n' "$path"
      "$acl" -get "$path" 2>&1
    } >>"$backup" 2>/dev/null
    if output=$("$acl" -add "$path" "$(entry_text "$path" "$perms" "$flags")" 2>&1); then
      if [[ -n $(find_index "$path" "$perms" "$flags") ]]; then
        applied=$((applied + 1))
        printf 'added      %s\n' "$path"
      else
        failed=$((failed + 1))
        printf 'UNVERIFIED %s (entry not found after add)\n' "$path"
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
