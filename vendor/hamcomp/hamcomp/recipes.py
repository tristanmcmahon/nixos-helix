"""Reviewed fixed build recipe. Execute only inside qualified local sandbox.

This module does not fetch or run commands; the trusted runner must supply
source and toolchain identities, workspace admission and containment.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Recipe:
    upstream_revision: str
    argv: tuple[str, ...]
    rom_name: str
    output: tuple[str, ...]          # paths (files or trees) collected after build
    source_tree_sha256: str          # digest of the pinned public source tree


SM64EX = Recipe(
    upstream_revision="d7ca2c04364a6dd0dac58b47151e04e26887e6f0",
    argv=("make", "-j4", "VERSION=us"),
    rom_name="baserom.us.z64",
    output=("build/us_pc/sm64.us.f3dex2e",),
    source_tree_sha256="d621ab6536f8bd64b9a7521c1c916700e24e200016030dadcfeb86233992c1ba",
)


def route_of(manifest) -> str:
    """The manifest-declared recipe route: "source" (default) or "nix"."""
    return manifest.route


# Spellings of a local path the strict ``./lib/<file>`` / ``./<file>`` scan would not follow, refused rather than silently
# left out of the approved identity. In a recipe: bare ``lib/x.nix``, the lib directory itself (``./lib``,
# ``"${./lib}/x"``, ``./lib + "/x"``), the recipe directory itself (``./.``), an interpolated path (``./${...}``),
# or a parent or absolute path reaching a lib (``../recipes/lib/x``, ``/.../recipes/lib/x``); recipes' build scripts use
# other relative paths freely. In a lib .nix file (shared code, held stricter): any bare relative or parent path.
# Full-line ``#`` comments are ignored.
_UNFOLLOWED_LIB = re.compile(rb"(?:^|[\s(\[=:;])lib/|\./lib(?![/A-Za-z0-9._-])|\.\./[A-Za-z0-9._/-]*\blib\b"
                             rb"|\./\.(?![A-Za-z0-9._-])|\./\$\{|(?:^|[\s(\[=:;\"])/[^\s\"';]*/recipes/lib\b")
_UNFOLLOWED = re.compile(rb"(?:^|[\s(\[])(?:\.\./|[A-Za-z0-9_-][A-Za-z0-9._-]*/[A-Za-z0-9._-])|\./lib(?![/A-Za-z0-9._-])"
                         rb"|\./\.(?![A-Za-z0-9._-])|\./\$\{|/recipes/lib\b")
_FULL_LINE_COMMENT = re.compile(rb"(?m)^[ \t]*#.*$")


def local_imports(recipe_file) -> dict[str, str]:
    """sha256 of every shared file under recipes/lib/ a recipe reaches, followed transitively: ``./lib/<file>`` in the
    recipe, ``./<file>`` inside a lib ``.nix`` file (relative to lib/). Other lib files (C sources) are hashed, not
    scanned.

    A recipe that uses shared code must be approved together with it: otherwise changing recipes/lib/ would change
    what a recipe builds without changing the digest the owner approved. A reference that leaves recipes/lib/, names
    no file, or uses a path spelling this scan does not follow is refused (fail closed)."""
    import hashlib
    from pathlib import Path
    recipe = Path(recipe_file).resolve()
    lib = recipe.parent / "lib"
    seen: dict[str, str] = {}
    todo = [(recipe, rb"\./lib/([A-Za-z0-9._-]+)", rb"\./lib/[A-Za-z0-9._-]+", _UNFOLLOWED_LIB)]
    while todo:
        path, pattern, strict, unfollowed = todo.pop()
        code = _FULL_LINE_COMMENT.sub(b"", path.read_bytes())
        bad = unfollowed.search(re.sub(strict, b" ", code))
        if bad:
            raise ValueError(f"recipe {recipe.name}: {path.name} references a local path as "
                             f"{bad.group(0).strip().decode(errors='replace')!r}; use ./lib/<file> (in lib: ./<file>)")
        for name in re.findall(pattern, code):
            name = name.decode()
            target = (lib / name).resolve()
            if name in seen:
                continue
            if target.parent != lib.resolve() or not target.is_file():
                raise ValueError(f"recipe {recipe.name} uses lib/{name}, which is not a file in recipes/lib/")
            seen[name] = hashlib.sha256(target.read_bytes()).hexdigest()
            if target.suffix == ".nix":
                todo.append((target, rb"\./([A-Za-z0-9._-]+)", rb"\./[A-Za-z0-9._-]+", _UNFOLLOWED))
    return {f"lib/{k}": v for k, v in sorted(seen.items())}


def nix_recipe_digest(recipe_file, attr: str, entrypoint: str) -> str:
    """The identity policy approves for a Nix recipe: route, attr, entrypoint, file bytes, and any shared lib files.

    A recipe with no ``./lib/`` imports has exactly the digest it always had (no "imports" key), so approved
    policies stay valid."""
    import hashlib
    from pathlib import Path
    from .evidence import digest_record
    record = {"route": "nix", "attr": attr, "entrypoint": entrypoint,
              "recipe_sha256": hashlib.sha256(Path(recipe_file).read_bytes()).hexdigest()}
    imports = local_imports(recipe_file)
    if imports:
        record["imports"] = imports
    return digest_record(record)


def recipe_digest(recipe: Recipe) -> str:
    """The identity policy approves: argv, outputs, ROM name and pinned source."""
    from .evidence import digest_record
    return digest_record({"argv": recipe.argv, "output": recipe.output,
                          "rom": recipe.rom_name, "source": recipe.source_tree_sha256})
