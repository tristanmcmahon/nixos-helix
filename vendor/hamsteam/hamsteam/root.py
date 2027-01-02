from __future__ import annotations

import os
from pathlib import Path


def resolve_root(explicit: Path | None = None) -> Path:
    """Resolve the directory that owns policy, caches and runtime state."""
    if explicit is not None:
        return explicit.expanduser().resolve()

    configured = os.environ.get("HAMSTEAM_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()

    source_checkout = Path(__file__).resolve().parents[1]
    xdg_config = Path(
        os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")
    ) / "hamsteam"
    candidates = [Path.cwd(), xdg_config, source_checkout]
    for candidate in candidates:
        if (candidate / "hamsteam.toml").is_file():
            return candidate.resolve()
    return xdg_config.resolve()
