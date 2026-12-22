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
# The autonomous workspace is a fixed-size ext4 image loop-mounted here, so the
# kernel enforces its ceiling independent of the worker. Helix creates the image
# once on the first approved host filesystem with headroom (never grows,
# reformats or deletes it unattended); hamComp only verifies the arrangement.
WORKSPACE = Path("/mnt/hamcomp-workspace")
# Approved hosts: (mount point, block-device label or UUID path). The image
# lives in the host's root as .hamcomp-workspace.img. games_nvme is preferred
# but had no headroom on 2026-12-12; helix_ssd_a is the approved alternative.
WORKSPACE_HOSTS = (
    (NVME_MOUNT, Path("/dev/disk/by-uuid/d07ac88e-34f6-4d56-9941-5ceaf52fd6bb")),
    (Path("/mnt/helix_ssd_a"), Path("/dev/disk/by-label/HELIX_SSD_A")),
)
WORKSPACE_IMAGE_NAME = ".hamcomp-workspace.img"
WORKSPACE_MIN = 2 * 1024 ** 3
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
    def inventory_dir(self) -> Path:
        return self.state / "inventory"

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
