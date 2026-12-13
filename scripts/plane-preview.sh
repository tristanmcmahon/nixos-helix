#!/usr/bin/env bash
# Prepare and qualify the coordinated Plane preview without activating it.
set -euo pipefail
umask 077
[[ $EUID != 0 ]] || { echo 'Run as the desktop user, not root.' >&2; exit 1; }
[[ $# == 0 ]] || { echo 'Usage: bash scripts/plane-preview.sh' >&2; exit 2; }
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
for cmd in git gh nix-build nix-shell nix-instantiate; do
    command -v "$cmd" >/dev/null || { printf 'Missing %s\n' "$cmd" >&2; exit 1; }
done
gh auth status
mkdir -p "$HOME/Projects"
stage=$(mktemp -d "$HOME/Projects/plane-preview.XXXXXXXX")
printf 'Staging candidates in %s\n' "$stage"
trap 'printf "\nPreview files retained: %s\n" "$stage"' EXIT
git -C "$root" diff --quiet
git -C "$root" diff --cached --quiet
# Freeze the exact Helix checkout, including the preview script, in the stage.
git clone --quiet --no-local "$root" "$stage/nixos-helix"
git -C "$stage/nixos-helix" checkout --quiet --detach "$(git -C "$root" rev-parse HEAD)"
for repo in hamTunes hamYak; do
    gh repo clone "tristanmcmahon/$repo" "$stage/$repo" -- \
        --branch aesthetics/plane-composition --single-branch
done
for repo in nixos-helix hamTunes hamYak; do
    printf '%s %s\n' "$repo" "$(git -C "$stage/$repo" rev-parse HEAD)"
done | tee "$stage/revisions.txt"

(
    cd "$stage/nixos-helix"
    # shellcheck source=/dev/null
    source scripts/release-environment.sh
    nix-build -E 'import ./packages/helix-theme-family.nix { pkgs = import <nixpkgs> {}; }' \
        -o "$stage/theme-assets"
    nix-shell -p python3 nodejs --run 'python3 scripts/test-theme-settings.py && node config/theme/chatgpt-plane/test.cjs'
    cd "$stage/hamYak"
    nix-build desktop/package.nix -o "$stage/hamyak-package"
)
(
    cd "$stage/hamTunes"
    QT_QPA_PLATFORM=offscreen nix --extra-experimental-features 'nix-command flakes' \
        shell --expr "$(cat nix/dev-runtime.nix)" --command \
        hamtunes-python -m unittest discover -s tests -v
)
# An independent mock can see candidate assets without publishing a live palette
# or reading the real music configuration, cache or session state.
mkdir -p "$stage/mock-config/helix/theme" "$stage/mock-state" \
    "$stage/mock-data" "$stage/mock-cache"
ln -s "$stage/theme-assets/generated/rosewood" "$stage/mock-config/helix/theme/current"
cat > "$stage/music-mock.sh" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
stage=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
palette=${1:-rosewood}
case "$palette" in fern|petrol|plum|oxide|amber|rosewood|hotdog) ;; *) exit 2 ;; esac
ln -s "$stage/theme-assets/generated/$palette" "$stage/mock-config/helix/theme/.next-$$"
mv -Tf "$stage/mock-config/helix/theme/.next-$$" "$stage/mock-config/helix/theme/current"
cd "$stage/hamTunes"
export XDG_CONFIG_HOME="$stage/mock-config"
export XDG_DATA_HOME="$stage/mock-data"
export XDG_STATE_HOME="$stage/mock-state"
export XDG_CACHE_HOME="$stage/mock-cache"
exec bash scripts/launch-helix.sh --mock
MOCK
chmod 700 "$stage/music-mock.sh"
printf '\nPREPARATION PASSED. No system activation, live palette publication, app restart or desktop registration.\n'
printf 'Preview music (mock): %q rosewood\n' "$stage/music-mock.sh"
printf 'Candidate hamYak package (live; close existing instance normally first): %q\n' "$stage/hamyak-package/bin/hamYak"
printf 'Optional ChatGPT temporary extension: %s\n' "$stage/nixos-helix/config/theme/chatgpt-plane/manifest.json"
printf 'Full desktop acceptance still requires an attended candidate activation and live app checks.\n'
