"""The ROM archive's collections, by explicit registration (owner decision D3, Operation Solemnace, 2026-12-28).

The archive root holds far more than hamComp can use: eXoDOS (half a terabyte of zips), eXoWin9x, ao486, AmigaVision,
disc platforms, and MAME, which must never be touched. An earlier denylist (skip ``mame*``, ``naomi``, ...) walked
everything else and hashed 641 eXoDOS zips (hazard H1, 2026-12-27). So every collection is now registered here, with
an access mode, and hamComp reads only what the registry allows:

* ``hash``: hamComp may walk this folder and hash the ROMs in it (platforms it can build today).
* ``catalogue``: a registered collection that hamComp never opens, walks or hashes. It is listed so the estate knows it
  exists and where; a catalogue reader (hamRez, the museum) may later read its metadata files, never its contents in bulk.
* Anything NOT registered is excluded by default. Nothing ever lists the archive root or looks inside a folder to
  decide whether to skip it: hamComp opens exactly ``<roms>/<directory>`` for each ``hash`` entry and nothing else.

A collection is an exact, case-sensitive folder name directly under the ROM root. A missing folder, a non-directory or
a symlink is ignored (never followed); inside a ``hash`` folder, symlinked files and directories are never followed.

To support a new platform, register its folder as ``hash`` in the same change that adds its first manifest. A test
checks that every shipped manifest's platform has a ``hash`` collection, so a recipe never silently finds nothing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

HASH = "hash"
CATALOGUE = "catalogue"
ACCESS_MODES = (HASH, CATALOGUE)


@dataclass(frozen=True)
class Collection:
    directory: str  # exact folder name directly under the ROM root
    platform: str   # for HASH: the manifest ``platform`` it serves; for CATALOGUE: a descriptive platform id
    access: str     # HASH or CATALOGUE


COLLECTIONS: tuple[Collection, ...] = (
    Collection("N64", "n64", HASH),
    Collection("SNES", "snes", HASH),
    Collection("eXoDOS", "dos", CATALOGUE),
    Collection("eXo95-97", "windows-9x", CATALOGUE),
)


def hashable(collections: tuple[Collection, ...] = COLLECTIONS) -> tuple[Collection, ...]:
    return tuple(c for c in collections if c.access == HASH)


def hash_platforms(collections: tuple[Collection, ...] = COLLECTIONS) -> frozenset[str]:
    return frozenset(c.platform for c in hashable(collections))


def present(roms: Path, collections: tuple[Collection, ...] = COLLECTIONS) -> list[tuple[Collection, Path]]:
    """(collection, path) for each HASH collection that exists as a real directory. Opens only those exact paths."""
    out = []
    for collection in hashable(collections):
        path = Path(roms) / collection.directory
        try:
            if path.is_dir() and not path.is_symlink():
                out.append((collection, path))
        except OSError:
            continue
    return out


def walk(roms: Path, tick=None, collections: tuple[Collection, ...] = COLLECTIONS):
    """Yield (collection, os.DirEntry) for every regular file under the HASH collections, in a stable order.

    Never follows symlinks and never opens a folder outside a HASH collection. ``tick(directory)`` (optional) is
    called once per directory entered, for progress reporting only.
    """
    for collection, top in present(roms, collections):
        stack = [str(top)]
        while stack:
            current = stack.pop()
            if tick is not None:
                tick(current)
            try:
                with os.scandir(current) as it:
                    children = sorted(it, key=lambda e: e.name)
            except OSError:
                continue
            dirs = []
            for entry in children:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        dirs.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        yield collection, entry
                except OSError:
                    continue
            stack.extend(reversed(dirs))
