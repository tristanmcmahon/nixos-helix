"""Proprietary game assets: three manufacturing routes and the safeguards that keep them local.

Owner direction 2026-12-31 (hamLife #75, #700, #753): support runtime injection (preferred), isolated private build workspaces, and
local Nix store inputs where they materially help, with enforceable safeguards against distributing original or derived assets.
"Do not assume that preferLocalBuild or allowSubstitutes alone guarantees local-only handling."

Routes
------
``runtime``          the ROM never enters any store: hamComp copies it per launch into a private runtime directory (the existing model).
``private-store``    an asset-dependent Nix build (a recompilation compiles the ROM's code into the binary) runs against a separate,
                     rootless Nix store under a 0700 directory, so neither the ROM nor any derived output enters the shared /nix/store,
                     which is world-readable and bound read-only into hamLife's engineering sandbox.
``host-store``       the ROM is a fixed-output input of the shared /nix/store. Not used by hamComp without a standing owner authorisation.

Safeguards (each tested; wiring status in docs/asset-handling.md: the publish guard is available, not yet wired)
--------------------------------------------
* ``preflight``: refuse an asset-dependent build when the effective Nix configuration could export store paths: remote builders, a
  post-build hook, a signing key, or any substituter other than the download-only allow-list.
* ``build_argv``: the private-store build pins those options off on its own command line as well, so a later configuration change
  cannot reach it.
* ``check_private_root``: the private store root must be owned by this user, mode 0700, and outside every path a sandbox binds.
* ``assert_publishable``: nothing under the private root may be published, archived to Git or copied to a release.
* ``record``: every asset-dependent build appends provenance (asset hashes and archive location, outputs, route, time) to the asset
  inventory on the private NAS state, never to Git.
"""
from __future__ import annotations

import json
import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path

ROUTES = ("runtime", "private-store", "host-store")
DOWNLOAD_ONLY_SUBSTITUTERS = frozenset({"https://cache.nixos.org", "https://cache.nixos.org/"})
# Paths a hamLife engineering sandbox, the CI guest or a publisher can see; a private root must be outside all of them.
SANDBOX_VISIBLE = ("/nix/store", "/run/current-system", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/tmp", "/var/tmp")
# Review of hamComp#112 (2026-12-31): build-hook and pre-build-hook both run arbitrary code over the build and were reachable through
# NIX_CONFIG or a user nix.conf; they are pinned off too, with the sandbox forced on and failed builds never kept.
PINNED_OPTIONS = (("builders", ""), ("build-hook", ""), ("pre-build-hook", ""), ("post-build-hook", ""), ("secret-key-files", ""),
                  ("diff-hook", ""), ("substituters", "https://cache.nixos.org/"), ("builders-use-substitutes", "false"),
                  ("sandbox", "true"), ("sandbox-fallback", "false"), ("keep-failed", "false"))
MAX_ASSET_BYTES = 64 * 1024 * 1024     # cartridge-era images only; optical discs and modern installs are out of scope


class AssetPolicyError(RuntimeError):
    pass


def parse_config(text: str) -> dict:
    """`nix config show` output as {key: value}."""
    out = {}
    for line in text.splitlines():
        key, sep, value = line.partition(" = ")
        if sep:
            out[key.strip()] = value.strip()
    return out


def preflight(config: dict) -> list:
    """Problems that make an asset-dependent build unsafe on this configuration; empty when it is safe."""
    problems = []
    if config.get("builders", "").strip():
        problems.append("remote builders are configured (builds could run, and outputs live, on another machine)")
    if config.get("post-build-hook", "").strip():
        problems.append("a post-build hook is configured (it receives every output path and could upload it)")
    if config.get("secret-key-files", "").strip():
        problems.append("a store signing key is configured (outputs are being prepared for distribution)")
    subs = set(config.get("substituters", "").split()) | set(config.get("extra-substituters", "").split())
    other = sorted(s for s in subs if s not in DOWNLOAD_ONLY_SUBSTITUTERS)
    if other:
        problems.append("substituters outside the download-only allow-list: " + ", ".join(other))
    if config.get("sandbox", "true") not in ("true", "relaxed"):
        problems.append("the Nix build sandbox is off")
    hook = config.get("build-hook", "").strip()
    if hook and not hook.endswith(" __build-remote"):
        problems.append("a custom build hook is configured (it is sent every derivation)")
    if config.get("pre-build-hook", "").strip():
        problems.append("a pre-build hook is configured (it runs as this user with access to the build)")
    if config.get("sandbox-fallback", "false") == "true":
        problems.append("sandbox-fallback is on (a build could run unsandboxed)")
    if config.get("keep-failed", "false") == "true":
        problems.append("keep-failed is on (failed build trees with assets would be kept)")
    if config.get("build-dir", "").strip():
        problems.append("a custom build-dir is configured (build trees could land outside the private root)")
    return problems


def clean_env(base: dict, empty_conf: Path) -> dict:
    """The environment for reading the configuration and for building: no NIX_CONFIG, no user nix.conf (an empty file instead),
    so preflight sees exactly what the build will use."""
    env = {k: v for k, v in base.items() if k not in ("NIX_CONFIG", "NIX_USER_CONF_FILES", "NIX_REMOTE", "NIX_CONF_DIR")}
    env["NIX_USER_CONF_FILES"] = str(empty_conf)
    return env


def read_config(env: dict, run=None) -> dict:
    """`nix config show` under ``env`` (use clean_env), parsed."""
    import subprocess
    run = run or subprocess.run
    out = run(["nix", "--extra-experimental-features", "nix-command", "config", "show"], capture_output=True, text=True,
              env=env, timeout=60, check=True)
    return parse_config(out.stdout)


def eligible(asset: Path, declared_sha256: str, registered_roots: list) -> None:
    """Clause 1 of the proposed authorisation, as a check: a cartridge-sized file from a registered root with the declared hash."""
    import hashlib
    asset = Path(asset)
    real = str(asset.resolve())
    if not any(real.startswith(str(Path(r).resolve()).rstrip("/") + "/") for r in registered_roots):
        raise AssetPolicyError(f"{asset} is not in a registered collection")
    size = asset.stat().st_size
    if size > MAX_ASSET_BYTES:
        raise AssetPolicyError(f"{asset} is {size} bytes: over the {MAX_ASSET_BYTES}-byte cartridge limit (discs are out of scope)")
    h = hashlib.sha256()
    with open(asset, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != declared_sha256.lower():
        raise AssetPolicyError(f"{asset} does not match the recipe's declared sha256")


def default_private_root(env=None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_DATA_HOME") or str(Path(env.get("HOME", "~")).expanduser() / ".local/share")
    return Path(base) / "hamcomp-private" / "store"


def check_private_root(root: Path, uid: int | None = None) -> None:
    """Raise unless ``root`` is a real directory, owned by us, mode 0700, and outside every sandbox-visible path."""
    root = Path(root)
    resolved = str(root.resolve())
    for visible in SANDBOX_VISIBLE:
        if resolved == visible or resolved.startswith(visible.rstrip("/") + "/"):
            raise AssetPolicyError(f"private store root {resolved} is inside {visible}, which a sandbox or publisher can see")
    try:
        st = os.lstat(root)
    except FileNotFoundError:
        raise AssetPolicyError(f"private store root {root} does not exist (create it with mode 0700)") from None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise AssetPolicyError(f"private store root {root} must be a real directory, not a link")
    if st.st_uid != (os.getuid() if uid is None else uid):
        raise AssetPolicyError(f"private store root {root} is not owned by this user")
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise AssetPolicyError(f"private store root {root} is readable by others (mode {oct(stat.S_IMODE(st.st_mode))}); use 0700")


def build_argv(root: Path, expr_file: Path, attr_args: dict, out_link: Path, nix="nix") -> list:
    """The private-store build command: every export path pinned off on the command line, and a gcroot (``out_link``, inside the
    private root) so the published output and its rollback survive garbage collection. Run it with ``clean_env``."""
    root, out_link = Path(root), Path(out_link)
    if not str(out_link.resolve()).startswith(str(root.resolve()).rstrip("/") + "/"):
        raise AssetPolicyError("the gcroot link must live inside the private root")
    argv = [nix, "--extra-experimental-features", "nix-command", "build", "--store", str(root), "--out-link", str(out_link),
            "--print-out-paths"]
    for key, value in PINNED_OPTIONS:
        argv += ["--option", key, value]
    argv += ["-f", str(expr_file)]
    for name, value in attr_args.items():
        p = str(value)
        if not re.fullmatch(r"/[A-Za-z0-9._+/-]+", p) or "//" in p or not os.path.exists(p):
            raise AssetPolicyError(f"--arg {name} must be an existing absolute path without spaces or quotes (no Nix expressions)")
        argv += ["--arg", name, p]
    return argv


def assert_publishable(path, private_root: Path) -> None:
    """Refuse to publish, archive or release anything that lives in, contains, or may be hard-linked to the private store.

    Available to callers; wiring it into hamComp's protected publish path is a follow-up (docs/asset-handling.md)."""
    p = str(Path(path).resolve())
    r = str(Path(private_root).resolve())
    if p == r or p.startswith(r.rstrip("/") + "/"):
        raise AssetPolicyError(f"{path} is a private asset-derived build output and is never published")
    if r.startswith(p.rstrip("/") + "/"):
        raise AssetPolicyError(f"{path} contains the private store and is never published whole")
    if Path(path).is_dir():
        targets = []
        for dp, dirs, fs in os.walk(path):          # os.walk does not follow links: every link (file or dir) is checked below
            targets += [Path(dp) / f for f in fs] + [Path(dp) / d for d in dirs]
    else:
        targets = [Path(path)]
    for t in targets:
        try:
            st = os.lstat(t)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode):                # a link a following publisher (tar -h, cp -L, rsync -L) would ship
            target = str(t.resolve())
            if target == r or target.startswith(r.rstrip("/") + "/") or r.startswith(target.rstrip("/") + "/"):
                raise AssetPolicyError(f"{t} links into the private store and is never published")
            continue
        if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
            raise AssetPolicyError(f"{t} is hard-linked; it cannot be shown not to be a private build output")


def record(inventory: Path, *, game: str, route: str, assets: list, outputs: list, now=None) -> dict:
    """Append one provenance record (assets: [{name, sha256, sha1, source}], outputs: [paths]) and return it."""
    if route not in ROUTES:
        raise AssetPolicyError(f"unknown route {route!r}")
    for a in assets:
        if not {"name", "sha256", "source"} <= set(a):
            raise AssetPolicyError("each asset needs a name, sha256 and source (its archive location)")
    entry = {"game": game, "route": route, "assets": assets, "outputs": [str(o) for o in outputs],
             "at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    inventory = Path(inventory).resolve()
    for parent in [inventory.parent, *inventory.parent.parents]:
        if (parent / ".git").exists():
            raise AssetPolicyError(f"the asset inventory must never live in a Git work tree ({parent})")
    inventory.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc = json.loads(inventory.read_text())
    except FileNotFoundError:
        doc = {"schema": 1, "builds": []}
    except (OSError, ValueError) as exc:     # never start over on a transient read error: that would erase provenance
        raise AssetPolicyError(f"the asset inventory could not be read ({type(exc).__name__}); nothing recorded") from None
    doc["builds"].append(entry)
    tmp = inventory.with_suffix(".tmp")
    try:
        os.unlink(tmp)                          # a leftover temp file (any mode, or a link) is never reused
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(doc, indent=1, sort_keys=True))
    os.replace(tmp, inventory)
    return entry
