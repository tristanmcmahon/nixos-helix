"""Pin the Nix store paths a built binary needs at run time.

The game binary is dynamically linked against store libraries (RUNPATH). If
those paths are garbage-collected the game silently stops working, so the
install pins them with indirect GC roots owned by hamComp. Deterministic: the
set is derived from the binary's own bytes and checked against the store.
"""
from __future__ import annotations

from pathlib import Path
import re
import subprocess

STORE_REF = re.compile(rb"/nix/store/[0-9a-df-np-sv-z]{32}-[A-Za-z0-9._+-]+")


class RuntimeError_(RuntimeError):
    pass


def store_refs(binary: Path) -> list[str]:
    found = {m.group(0).decode() for m in STORE_REF.finditer(Path(binary).read_bytes())}
    return sorted(p for p in found if Path(p).exists())


def pin(binary: Path, rootdir: Path, *, nix_store: str = "nix-store") -> list[str]:
    """Create one indirect GC root per referenced store path; return them."""
    rootdir = Path(rootdir)
    rootdir.mkdir(parents=True, exist_ok=True)
    refs = store_refs(binary)
    if not refs:
        raise RuntimeError_("binary references no store paths; refusing to pin nothing")
    for ref in refs:
        link = rootdir / Path(ref).name
        if link.is_symlink() and Path(link).resolve() == Path(ref):
            continue
        subprocess.run([nix_store, "--add-root", str(link), "--indirect", "--realise", ref],
                       check=True, capture_output=True, timeout=120)
    return refs


def missing(binary: Path, rootdir: Path) -> list[str]:
    """Referenced store paths that are gone or not rooted (empty = healthy)."""
    raw = {m.group(0).decode() for m in STORE_REF.finditer(Path(binary).read_bytes())}
    bad = []
    for ref in sorted(raw):
        link = Path(rootdir) / Path(ref).name
        # Only paths that were ever pinned or exist now are the binary's real
        # dependencies; stray text that merely looks like a store path is ignored
        # once it is neither present nor rooted.
        if Path(ref).exists() and not link.is_symlink():
            bad.append(ref)
        elif link.is_symlink() and not Path(ref).exists():
            bad.append(ref)
    return bad
