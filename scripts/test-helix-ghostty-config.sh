#!/usr/bin/env bash
# Fixture for the Ghostty configuration writer (scripts/helix-ghostty-config.sh),
# run directly -- not a reimplementation -- against disposable directories.
set -euo pipefail
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
script="$repo_root/scripts/helix-ghostty-config.sh"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

mkdir -p "$scratch/etc/profiles" "$scratch/home/config"
printf 'theme = fern\n' > "$scratch/etc/config.ghostty"
printf 'main profile\n' > "$scratch/etc/profiles/main.ghostty"

run_writer() {
  env -i \
    HOME="$scratch/home" \
    XDG_CONFIG_HOME="$scratch/home/config" \
    HELIX_GHOSTTY_SOURCE="$scratch/etc/config.ghostty" \
    HELIX_GHOSTTY_PROFILES_DIR="$scratch/etc/profiles" \
    PATH="$PATH" \
    bash "$script"
}

# First run: installs the config and initialises the profile exactly once.
run_writer
dest="$scratch/home/config/ghostty/config.ghostty"
profile="$scratch/home/config/ghostty/profile.ghostty"
cmp -s "$scratch/etc/config.ghostty" "$dest"
cmp -s "$scratch/etc/profiles/main.ghostty" "$profile"
[[ ! -e "$dest.pre-nixos" ]]

# A locally edited profile is never reset by a later run.
printf 'moss profile\n' > "$profile"
run_writer
[[ $(<"$profile") == 'moss profile' ]]

# Changing the repository-owned source backs up the prior destination once,
# and only once, and the destination always ends up matching the new source.
printf 'theme = moss\n' > "$scratch/etc/config.ghostty"
run_writer
cmp -s "$scratch/etc/config.ghostty" "$dest"
[[ $(<"$dest.pre-nixos") == 'theme = fern' ]]
printf 'theme = slate\n' > "$scratch/etc/config.ghostty"
run_writer
[[ $(<"$dest.pre-nixos") == 'theme = fern' ]]

# Operation Zokor's actual incident: a write that fails partway through must
# never truncate or corrupt the live file it was about to replace. Mock only
# `cp`, the exact point that failed under real disk exhaustion, and use the
# real script otherwise.
mock_bin=$(mktemp -d)
cat > "$mock_bin/cp" <<'MOCK'
#!/usr/bin/env bash
# Simulate ENOSPC: truncate the destination, as a real failed write would,
# then fail -- proving the writer never targets the live file directly.
dest=${@: -1}
: > "$dest"
exit 1
MOCK
chmod +x "$mock_bin/cp"
before=$(<"$dest")
if env -i \
  HOME="$scratch/home" \
  XDG_CONFIG_HOME="$scratch/home/config" \
  HELIX_GHOSTTY_SOURCE="$scratch/etc/config.ghostty" \
  HELIX_GHOSTTY_PROFILES_DIR="$scratch/etc/profiles" \
  PATH="$mock_bin:$PATH" \
  bash "$script"; then
  printf 'Writer unexpectedly succeeded with a failing cp.\n' >&2
  exit 1
fi
[[ $(<"$dest") == "$before" ]] || {
  printf 'A failed write corrupted the live configuration: %s\n' "$dest" >&2
  exit 1
}
rm -rf -- "$mock_bin"

printf 'Ghostty configuration writer fixtures passed.\n'
