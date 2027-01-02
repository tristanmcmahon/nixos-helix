"""Capacity-first Steam storage allocator, actuator, and quiet maintainer."""

__version__ = "0.8.0a1"

# Explicit user removals are part of the same high-confidence ineligibility set
# used by balancing and actuator validation. Keeping this mutation at package
# initialisation means direct library users and tests see the same policy as CLI.
from . import balance as _balance
_balance.INELIGIBLE.add("REMOVED")
