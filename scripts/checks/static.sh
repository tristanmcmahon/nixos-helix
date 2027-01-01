#!/usr/bin/env bash

# Sourced by scripts/check.sh; shares its strict mode and validation context.

static_started=$SECONDS
printf 'Checking deterministic release selection...\n'
expected_release=$(nix-instantiate --eval --raw -E '(import ./release.nix).nixosRelease')
selected_nixpkgs=$HELIX_SELECTED_NIXPKGS
release_selection=$(
  NIX_PATH=/deliberately/invalid \
    HELIX_NIXPKGS_PATH="$selected_nixpkgs" \
    bash -c 'source "$1" >/dev/null; printf "%s|%s|%s\n" "$HELIX_SELECTED_RELEASE" "$HELIX_SELECTED_NIXPKGS" "$NIX_PATH"' \
    _ "$repo_root/scripts/release-environment.sh"
)
[[ $release_selection == "$expected_release|$selected_nixpkgs|nixpkgs=$selected_nixpkgs:nixos-config=$repo_root/configuration.nix:$selected_nixpkgs" ]]

# Model the graphical installer: an explicit readable tree must work even when
# no root channel is involved. The symlink also proves canonicalisation.
ln -s -- "$selected_nixpkgs" "$temporary_directory/explicit-nixpkgs"
explicit_selection=$(
  NIX_PATH=/deliberately/invalid \
    HELIX_NIXPKGS_PATH="$temporary_directory/explicit-nixpkgs" \
    bash -c 'source "$1" >/dev/null; printf "%s|%s\n" "$HELIX_SELECTED_RELEASE" "$HELIX_SELECTED_NIXPKGS"' \
    _ "$repo_root/scripts/release-environment.sh"
)
[[ $explicit_selection == "$expected_release|$selected_nixpkgs" ]]
if HELIX_NIXPKGS_PATH=/deliberately/missing \
  bash -c 'source "$1"' _ "$repo_root/scripts/release-environment.sh" >/dev/null 2>&1; then
  printf 'release-environment accepted an unreadable explicit Nixpkgs source.\n' >&2
  exit 1
fi
# Without an override the pinned tree from nixpkgs.json is selected, whatever
# NIX_PATH or the root channel say.
pinned_nixpkgs=$(nix-instantiate --eval --raw -E "\"\${import $repo_root/nixpkgs.nix}\"")
# Both selection paths must name the same store path for the same pin.
pinned_selection=$(
  NIX_PATH=/deliberately/invalid bash -c \
    'unset HELIX_NIXPKGS_PATH; source "$1" >/dev/null; printf "%s|%s\n" "$HELIX_SELECTED_RELEASE" "$HELIX_SELECTED_NIXPKGS"' \
    _ "$repo_root/scripts/release-environment.sh"
)
[[ $pinned_selection == "$expected_release|$(readlink -f "$pinned_nixpkgs")" ]]

helix_timing "subphase=static-release-selection seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Checking Nix formatting...\n'
PYTHONPYCACHEPREFIX=$temporary_directory \
  python3 -m py_compile scripts/*.py scripts/reinstall/*.py

while IFS= read -r nix_file; do
  temporary_file="$temporary_directory/${nix_file//\//_}"
  cp -- "$nix_file" "$temporary_file"
  nixfmt "$temporary_file"
  if ! cmp -s -- "$nix_file" "$temporary_file"; then
    printf 'Formatting required: %s\n' "$nix_file" >&2
    diff -u -- "$nix_file" "$temporary_file" || true
    exit 1
  fi
# vendor/ holds byte-for-byte upstream snapshots (vendor/README.md); their style
# belongs to their own repositories. They are still evaluated and built.
done < <(find . -name '*.nix' -type f ! -name hardware-configuration.nix ! -path './vendor/*' -print | sort)

helix_timing "subphase=static-nix-format seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Checking shell syntax...\n'
mapfile -t shell_files < <(find scripts -type f -name '*.sh' -print | sort)
bash -n "${shell_files[@]}"
# scripts/checks holds sourced fragments; everything else is checked directly.
mapfile -t top_level_shell_files < <(find scripts scripts/reinstall -maxdepth 1 -type f -name '*.sh' -print | sort)

if grep -Eq '\b(mkfs|parted|fdisk|sgdisk|wipefs|mount|umount|swapon|swapoff|mkswap|e2label|fatlabel)\b' \
  scripts/reinstall/backup.sh scripts/reinstall/preflight.sh \
  scripts/reinstall/postflight.sh scripts/reinstall/restore.sh \
  scripts/reinstall/check-storage.sh; then
  printf 'A destructive storage command entered a read-only reinstall helper.\n' >&2
  exit 1
fi

helix_timing "subphase=static-shell-syntax seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Running ShellCheck...\n'
shellcheck -x "${top_level_shell_files[@]}"

helix_timing "subphase=static-shellcheck seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Checking Nix dead code and lint...\n'
deadnix --fail --exclude hardware-configuration.nix vendor -- .
statix check -i 'vendor/*' -i hardware-configuration.nix .

helix_timing "subphase=static-nix-lint seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Checking repository-local module boundaries...\n'
if grep -Rqs '../../hamCade' profiles; then
  printf 'A NixOS profile still imports the sibling private hamCade checkout.\n' >&2
  exit 1
fi
if grep -RqiE 'arcade|mame' profiles/emulation.nix profiles/emulation; then
  printf 'Generic Helix emulation regained arcade/MAME ownership; arcade belongs to hamCade.\n' >&2
  exit 1
fi

helix_timing "subphase=static-module-boundaries seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Checking Ghostty event-loop backend policy...\n'
# Preserve the tested epoll workaround while the kernel/Ghostty attribution
# remains under investigation. The repo owns the user baseline deployed at login.
[[ $(grep -Ec '^[[:space:]]*async-backend[[:space:]]*=' config/ghostty/config.ghostty) -eq 1 ]]
grep -Eq '^async-backend[[:space:]]*=[[:space:]]*epoll[[:space:]]*$' config/ghostty/config.ghostty

helix_timing "subphase=static-ghostty seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Checking Git whitespace...\n'
git diff --check

helix_timing "subphase=static-whitespace seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Checking documentation links and tracked secrets...\n'
python3 scripts/check-docs.py
python3 scripts/check-test-coverage.py
python3 scripts/check-modules.py
if git ls-files | grep -Eq '(^|/)(id_(rsa|dsa|ecdsa|ed25519)|.*credentials.*|infernalnexus-smb)$'; then
  printf 'A credential or private-key-shaped file is tracked.\n' >&2
  exit 1
fi
if git ls-files | grep -Ei \
  '(^|/)(COMPLETE|SHA256SUMS|.*\.(tar|tar\.(gz|xz|zst)|tgz|zip|7z))$'; then
  printf 'A backup marker, checksum manifest, or archive-shaped file is tracked.\n' >&2
  exit 1
fi
if git grep -Il '' -- ':!.git' | xargs grep -El \
  -- '-----BEGIN (OPENSSH|RSA|EC|DSA) PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{20,}' >/dev/null; then
  printf 'A private key or token-shaped value is present in tracked content.\n' >&2
  exit 1
fi

helix_timing "subphase=static-docs-and-secrets seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Checking vendored snapshot provenance...\n'
python3 - <<'PY'
import json, pathlib, re
sources = json.loads(pathlib.Path("vendor/sources.json").read_text(encoding="utf-8"))
for name, source in sources.items():
    assert re.fullmatch(r"[0-9a-f]{40}", source["commit"]), name
    for path in source["paths"]:
        assert (pathlib.Path("vendor") / name / path).exists(), f"vendor/{name}/{path}"
assert sorted(sources) == sorted(p.name for p in pathlib.Path("vendor").iterdir() if p.is_dir())
PY

helix_timing "subphase=static-vendor-provenance seconds=$((SECONDS - static_started))"

static_started=$SECONDS
printf 'Validating the Helix theme family and merge fixtures...\n'
fixture_started=$SECONDS
python3 scripts/test-theme-settings.py
python3 scripts/test-panel-consolidate.py
python3 "$repo_root/scripts/test-firefox-theme.py"
helix_timing "subphase=fixture-theme seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
printf 'Running the Named Plane and panel applet fixtures...\n'
# These execute the real KWin script and applet functions; node is required
# (shell.nix), so the behavioural cases can never be silently skipped here.
command -v node >/dev/null
node scripts/test-named-planes.cjs >/dev/null
node scripts/test-ghostty-identity.cjs >/dev/null
node scripts/test-activity-lamps.cjs >/dev/null
# Every factory feature test runs, so a new one needs no edit here (scripts/check-test-coverage.py checks this glob stays).
for feature_test in tests/test_issue_*_feature.py; do
  python3 "$feature_test"
done
helix_timing "subphase=fixture-planes-applets seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
python3 scripts/test-fan-commission.py
helix_timing "subphase=fixture-fan seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
python3 tests/test-benchmark-profile.py
python3 tests/test-game-benchmarks.py
# The NVIDIA driver's tools live in its `bin` output; `${...nvidia.package}/bin/nvidia-smi` does not exist
# (the knob's first attended actuation failed on it, 1 Jan 2027).
if grep -rn --include='*.nix' 'nvidia\.package}/bin' . ; then
  echo "static: use config.hardware.nvidia.package.bin for nvidia-smi and the other driver tools" >&2
  exit 1
fi
# helix-environment (hamLife #831): read-only snapshot and shadow engine, offline fixtures only.
python3 tests/test-helix-environment.py
python3 tests/test-helix-environment-knob.py
python3 tests/test-resource-arbitration.py
# Helix CI host platform: admission, recovery, scratch image and drop-ins
# (systemd-analyze verify on throwaway units; offline, no unit started).
python3 tests/test-helix-ci-platform.py
# Helix CI guest supervisor and trusted runner (ci/): offline, no VM, no root.
python3 tests/test-helix-ci-supervisor.py
# Helix CI host verdict, pack, fetch and dispatcher (scripts/helix-ci-*.py):
# offline, no unit, VM or root; systemd is a fake.
python3 tests/test-helix-ci-verdict.py
python3 tests/test-helix-ci-dispatch-local.py
# Helix CI shadow mode (increment 4): broker, poller, download, queue;
# offline (fake GitHub, a local remote), no token minted, no unit started.
python3 tests/test-helix-ci-shadow.py
python3 tests/test-inference-lease.py
# systemd-analyze verify of the Helix CI units with the platform drop-ins
# (evaluation only, so cheap enough for every quick check).
# shellcheck source=scripts/checks/helix-ci.sh
source "$repo_root/scripts/checks/helix-ci.sh"
helix_timing "subphase=fixture-benchmark-profile seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
python3 scripts/test-zed-agent-setup.py
helix_timing "subphase=fixture-zed-agent seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
bash scripts/test-claude-placement.sh
helix_timing "subphase=fixture-claude-placement seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
bash scripts/test-openclaw-mcp.sh
helix_timing "subphase=fixture-openclaw-mcp seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
bash scripts/test-helix-health.sh
helix_timing "subphase=fixture-health-gate seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
./scripts/test-wait-for-nas.sh
./scripts/test-roms-check.sh
./scripts/test-egress-refresh.sh
./scripts/test-worker-closure.sh
helix_timing "subphase=fixture-nas-wait seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
./scripts/test-helix-deploy-isolated.sh
helix_timing "subphase=fixture-isolated-deploy seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
bash scripts/test-helix-deploy-safety.sh
helix_timing "subphase=fixture-deploy-safety seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
bash scripts/test-helix-deploy-integration.sh
helix_timing "subphase=fixture-deploy-integration seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
bash scripts/test-helix-ghostty-config.sh
helix_timing "subphase=fixture-ghostty-config seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
bash scripts/test-golden-profile-generation.sh
helix_timing "subphase=fixture-golden-profile seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
./scripts/test-named-checks.sh
helix_timing "subphase=fixture-named-invariants seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
./scripts/reinstall/test-safety.sh
helix_timing "subphase=fixture-reinstall-safety seconds=$((SECONDS - fixture_started))"

fixture_started=$SECONDS
./scripts/reinstall/test-restore.sh
helix_timing "subphase=fixture-reinstall-restore seconds=$((SECONDS - fixture_started))"

helix_timing "subphase=static-fixtures seconds=$((SECONDS - static_started))"
