"""Protected installations (owner decision 2027-01-01, First Light item 3).

A title is protected when its override says ``protect = true`` or names the specialist Hams that depend on it
(``dependents = ["hamLout"]``). A protected title is immune to every automatic path: capacity eviction, capacity relief,
ordinary tier optimisation (promote, demote, SATA rebalance, forced re-pin) and policy uninstall. This is checked when
planning and again, against the live overrides, immediately before apply. The only way to relocate one is an attended
owner move (``hamsteam plan --move``), which refuses a title with dependents unless the owner acknowledges them.
"""
from __future__ import annotations

OWNER_MOVE = "OWNER_MOVE"


def dependents(override: dict | None) -> list[str]:
    value = (override or {}).get("dependents") or []
    return sorted({str(name) for name in value}) if isinstance(value, list) else []


def is_protected(override: dict | None) -> bool:
    return (override or {}).get("protect") is True or bool(dependents(override))


def describe(override: dict | None) -> str:
    names = dependents(override)
    return f"protected (specialist dependents: {', '.join(names)})" if names else "protected"
