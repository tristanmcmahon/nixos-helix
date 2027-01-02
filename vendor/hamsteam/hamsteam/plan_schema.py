from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from .storage import SafetyError

PLAN_SCHEMA = "hamsteam.capacity-plan"
PLAN_SCHEMA_VERSION = 2
FUTURE_CLOCK_TOLERANCE = dt.timedelta(minutes=5)


def stamp_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Mark a generated plan with the exact format understood by this release."""
    plan["schema"] = PLAN_SCHEMA
    plan["schema_version"] = PLAN_SCHEMA_VERSION
    return plan


def _require_mapping(plan: dict[str, Any], key: str) -> dict[str, Any]:
    value = plan.get(key)
    if not isinstance(value, dict):
        raise SafetyError(f"hamSteam plan field {key!r} must be an object")
    return value


def _require_list(plan: dict[str, Any], key: str) -> list[Any]:
    value = plan.get(key)
    if not isinstance(value, list):
        raise SafetyError(f"hamSteam plan field {key!r} must be an array")
    return value


def validate_plan_document(plan: object) -> dict[str, Any]:
    """Validate the versioned, action-bearing plan envelope.

    Live topology, Steam state and action provenance are deliberately checked
    later, immediately before apply. This function establishes only that the
    saved document is the exact plan format this release knows how to inspect.
    """
    if not isinstance(plan, dict):
        raise SafetyError("hamSteam plan must be a JSON object")

    schema = plan.get("schema")
    version = plan.get("schema_version")
    if schema is None and version == 1:
        raise SafetyError(
            "Legacy hamSteam plan schema 1 cannot be applied; run hamsteam plan again"
        )
    if schema != PLAN_SCHEMA:
        raise SafetyError(f"Unsupported hamSteam plan schema {schema!r}")
    if version != PLAN_SCHEMA_VERSION:
        raise SafetyError(
            f"Unsupported hamSteam plan schema version {version!r}; "
            f"this release requires {PLAN_SCHEMA_VERSION}"
        )

    generated_at = plan.get("generated_at")
    if not isinstance(generated_at, str):
        raise SafetyError("hamSteam plan generated_at must be an ISO timestamp")
    try:
        stamp = dt.datetime.fromisoformat(generated_at)
    except ValueError as exc:
        raise SafetyError("hamSteam plan generated_at is invalid") from exc
    if stamp.tzinfo is None:
        raise SafetyError("hamSteam plan generated_at must include a timezone")

    _require_mapping(plan, "live_fingerprint")
    _require_mapping(plan, "prediction")
    _require_mapping(plan, "summary")
    _require_list(plan, "games")
    actions = _require_list(plan, "actions")

    appids: set[int] = set()
    for index, action in enumerate(actions):
        if not isinstance(action, dict):
            raise SafetyError(f"hamSteam plan action {index} must be an object")
        raw_appid = action.get("appid")
        raw_size = action.get("size_bytes")
        if type(raw_appid) is not int or type(raw_size) is not int:
            raise SafetyError(
                f"hamSteam plan action {index} has invalid appid or size_bytes"
            )
        appid = raw_appid
        size = raw_size
        if appid <= 0 or size <= 0:
            raise SafetyError(
                f"hamSteam plan action {index} requires positive appid and size_bytes"
            )
        if appid in appids:
            raise SafetyError(f"hamSteam plan contains multiple actions for AppID {appid}")
        appids.add(appid)

        kind = action.get("action")
        if kind not in {"MOVE", "UNINSTALL", "INSTALL"}:
            raise SafetyError(f"hamSteam plan action {index} has unsupported type {kind!r}")
        if kind in {"MOVE", "UNINSTALL"} and not action.get("source"):
            raise SafetyError(f"hamSteam plan action {index} has no source")
        if kind in {"MOVE", "INSTALL"} and not action.get("destination"):
            raise SafetyError(f"hamSteam plan action {index} has no destination")
        if kind == "MOVE" and action.get("source") == action.get("destination"):
            raise SafetyError(f"hamSteam plan action {index} moves to its current source")

    return plan


def validate_plan_age(
    plan: dict[str, Any],
    max_age_days: float,
    *,
    now: dt.datetime | None = None,
) -> None:
    validate_plan_document(plan)
    generated = dt.datetime.fromisoformat(plan["generated_at"])
    current = now or dt.datetime.now(dt.timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must include a timezone")
    if generated > current + FUTURE_CLOCK_TOLERANCE:
        raise SafetyError("hamSteam plan timestamp is in the future; regenerate it")
    if current - generated > dt.timedelta(days=float(max_age_days)):
        raise SafetyError("hamSteam plan is stale; run hamsteam plan again")


def load_plan(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SafetyError(f"hamSteam plan does not exist: {path}") from exc
    except OSError as exc:
        raise SafetyError(f"Cannot read hamSteam plan {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise SafetyError(f"hamSteam plan is not valid JSON: {path}") from exc
    return validate_plan_document(payload)
