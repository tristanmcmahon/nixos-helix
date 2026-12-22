"""Reviewed fixed build recipe. Execute only inside qualified local sandbox.

This module does not fetch or run commands; the trusted runner must supply
source and toolchain identities, workspace admission and containment.
"""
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


def nix_recipe_digest(recipe_file, attr: str, entrypoint: str) -> str:
    """The identity policy approves for a Nix recipe: route, attr, entrypoint, file bytes."""
    import hashlib
    from pathlib import Path
    from .evidence import digest_record
    return digest_record({"route": "nix", "attr": attr, "entrypoint": entrypoint,
                          "recipe_sha256": hashlib.sha256(Path(recipe_file).read_bytes()).hexdigest()})


def recipe_digest(recipe: Recipe) -> str:
    """The identity policy approves: argv, outputs, ROM name and pinned source."""
    from .evidence import digest_record
    return digest_record({"argv": recipe.argv, "output": recipe.output,
                          "rom": recipe.rom_name, "source": recipe.source_tree_sha256})
