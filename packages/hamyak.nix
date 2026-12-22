{ pkgs }:

# hamYak, the owner's Helix messaging workspace (owner decision 7 of
# 2026-12-22; HLX-11). hamYak owns its packaging and all of its behaviour: this
# builds the reviewed snapshot in vendor/hamyak with hamYak's own
# desktop/package.nix, which runs its unit tests and installs bin/hamYak and the
# org.helix.hamYak desktop entry. hamYak is private, so Helix vendors it rather
# than fetching it.
import ../vendor/hamyak/desktop/package.nix { inherit pkgs; }
