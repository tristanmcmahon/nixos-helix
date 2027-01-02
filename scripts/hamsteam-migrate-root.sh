#!/usr/bin/env bash
# One-time move of hamSteam's policy and runtime state out of the development checkout into the
# owner-managed root that services/hamsteam.nix uses (~/.config/hamsteam). Run it as the Helix user,
# before or after switching to the generation that pins hamSteam. Idempotent; copies, never deletes.
#   scripts/hamsteam-migrate-root.sh [--dry-run]
set -euo pipefail
src=${HAMSTEAM_CHECKOUT:-$HOME/Projects/hamSteam}
dst=${XDG_CONFIG_HOME:-$HOME/.config}/hamsteam
dry=0; [[ ${1:-} == --dry-run ]] && dry=1
run() { if (( dry )); then printf '[dry-run]'; printf ' %q' "$@"; echo; else "$@"; fi; }

if [[ -f $dst/hamsteam.toml ]]; then
  echo "Already migrated: $dst/hamsteam.toml exists. Nothing copied."
else
  [[ -f $src/hamsteam.toml ]] || { echo "No policy at $src/hamsteam.toml; nothing to migrate." >&2; exit 1; }
  if systemctl --user is-active --quiet hamsteam-maintain.service; then
    echo "hamsteam-maintain is running; try again when it finishes." >&2; exit 1
  fi
  run mkdir -p "$dst"
  # Policy, then runtime state. Code is never copied: it comes from the pinned vendored snapshot.
  for item in hamsteam.toml overrides.toml removed-games.json cache \
              hamsteam-observed.runtime.json hamsteam-service.runtime.json \
              hamsteam-balance-plan.json hamsteam-balance-report.md; do
    [[ -e $src/$item ]] && run cp -a -- "$src/$item" "$dst/$item"
  done
  echo "Copied policy and state from $src to $dst (originals left in place; they are no longer live)."
fi

# A user wrapper in ~/.local/bin outranks the system `hamsteam` and would keep running checkout code
# against the checkout's policy. Move it aside only if it is exactly the known legacy wrapper.
wrapper=$HOME/.local/bin/hamsteam
legacy=$'#!/usr/bin/env bash\nset -euo pipefail\ncd "'"$src"$'"\nexec python3 hamsteam.py "$@"'
if [[ -f $wrapper ]]; then
  if [[ $(cat "$wrapper") == "$legacy" ]]; then
    run mv -- "$wrapper" "$wrapper.pre-pin"
    echo "Moved the legacy ~/.local/bin/hamsteam wrapper aside ($wrapper.pre-pin)."
  else
    echo "Warning: $wrapper is not the known legacy wrapper and still shadows the system hamsteam; review it." >&2
  fi
fi

if (( ! dry )); then
  echo "Verifying the new root with a read-only status:"
  python3 "$src/hamsteam.py" status --root "$dst" | sed -n '1,8p'
fi
