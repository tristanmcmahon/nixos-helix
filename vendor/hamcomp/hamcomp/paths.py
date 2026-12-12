"""NAS-first path contract; production mounts are checked before access."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

NAS_MOUNT = Path("/mnt/infernalnexus/nas1")
ROM_MOUNT = Path("/mnt/infernalnexus/roms")
NVME_MOUNT = Path("/mnt/games_nvme")
NAS_STATE = NAS_MOUNT / "data/hamcomp"
# The discovery worker never sees the owner's nas1 mount. A dedicated,
# host-provisioned SMB account mounts only its own subtree here.
DISCOVERY_MOUNT = Path("/mnt/hamcomp-discovery")
DISCOVERY_SOURCE = "//192.168.1.8/nas1/data/hamcomp/autonomy/discovery"
WORKSPACE = NVME_MOUNT / "hamcomp"
# The workspace is a fixed-size ext4 image loop-mounted at WORKSPACE, so the
# kernel, not worker discipline, enforces the ceiling. Helix creates it once
# (never grows or reformats it unattended); hamComp only verifies it.
WORKSPACE_IMAGE = NVME_MOUNT / ".hamcomp-workspace.img"
WORKSPACE_MIN = 4 * 1024 ** 3
GIB = 1024 ** 3
WORKSPACE_LIMIT = 20 * GIB


@dataclass(frozen=True)
class Paths:
    roms: Path
    state: Path
    manifests: Path
    workspace: Path = WORKSPACE
    # Explicitly constructed Paths are for isolated fixtures. CLI defaults
    # always enable production mount checks, even with environment overrides.
    production: bool = False

    @property
    def hash_cache(self) -> Path:
        return self.state / "rom-hashes.json"

    @property
    def candidates(self) -> Path:
        return self.state / "candidates.json"


def default_paths(env: dict[str, str] | None = None) -> Paths:
    env = os.environ if env is None else env
    home = Path(env.get("HOME", "~")).expanduser()
    return Paths(
        roms=Path(env.get("HAMCOMP_ROMS", str(ROM_MOUNT))),
        state=Path(env.get("HAMCOMP_STATE", str(NAS_STATE))),
        manifests=Path(env.get("HAMCOMP_MANIFESTS", str(home / "Projects/hamComp/manifests"))),
        workspace=WORKSPACE,
        production=True,
    )
