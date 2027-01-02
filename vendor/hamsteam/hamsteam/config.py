from __future__ import annotations

import math
import re
import tomllib
from pathlib import Path


class ConfigError(ValueError):
    pass


def _is_finite(value: object) -> bool:
    try:
        return math.isfinite(value)  # type: ignore[arg-type]
    except (OverflowError, TypeError):
        return False


_RESERVE_KEYS = ("nvme_minimum_free_fraction", "sata_minimum_free_fraction")


_BUDGET_KEYS = {
    "sata": (("permanent_free_fraction", True), ("patch_staging_reserve_gib", False)),
    "nvme": (
        ("ollama_reserve_gib", False),
        ("operational_headroom_gib", False),
        ("patch_staging_reserve_gib", False),
    ),
}


def _validate_budgets(config: dict) -> None:
    for table_name, keys in _BUDGET_KEYS.items():
        if table_name not in config:
            continue
        table = config[table_name]
        if not isinstance(table, dict):
            raise ConfigError(f"[{table_name}] must be a table, got {table!r}")
        for key, is_fraction in keys:
            if key not in table:
                continue
            value = table[key]
            name = f"{table_name}.{key}"
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ConfigError(f"{name} must be a number, got {value!r}")
            if is_fraction:
                if not (0 <= value < 1):  # NaN fails too
                    raise ConfigError(
                        f"{name} must satisfy 0 <= value < 1, got {value!r}"
                    )
            elif not (value >= 0):  # NaN fails too
                raise ConfigError(f"{name} must be >= 0, got {value!r}")


# (section, key, kind); kind: "pos" > 0, "nonneg" >= 0, "frac" 0 <= v < 1, "bool"
_RUNTIME_KEYS = (
    ("balance", "steam_action_timeout_seconds", "pos"),
    ("balance", "sata_rebalance_threshold_fraction", "frac"),
    ("balance", "max_marginal_move_gib", "nonneg"),
    ("balance", "interesting_suppressed_move_gib", "nonneg"),
    ("balance", "cloud_sync_after_install", "bool"),
    ("plan", "max_age_days", "pos"),
    ("benchmark", "max_age_days", "pos"),
    ("metadata", "cache_max_age_days", "pos"),
    ("metadata", "request_delay_seconds", "nonneg"),
    ("metadata", "compatibility_request_delay_seconds", "nonneg"),
)


def _validate_runtime_settings(config: dict) -> None:
    for section in ("balance", "plan", "benchmark", "metadata"):
        if section in config and not isinstance(config[section], dict):
            raise ConfigError(f"[{section}] must be a table, got {config[section]!r}")
    for section, key, kind in _RUNTIME_KEYS:
        table = config.get(section)
        if table is None or key not in table:
            continue
        value = table[key]
        name = f"{section}.{key}"
        if kind == "bool":
            if not isinstance(value, bool):
                raise ConfigError(f"{name} must be a boolean, got {value!r}")
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{name} must be a number, got {value!r}")
        # comparisons are written so NaN fails them
        if kind == "pos" and not (value > 0):
            raise ConfigError(f"{name} must be > 0, got {value!r}")
        if kind == "nonneg" and not (value >= 0):
            raise ConfigError(f"{name} must be >= 0, got {value!r}")
        if kind == "frac" and not (0 <= value < 1):
            raise ConfigError(f"{name} must satisfy 0 <= value < 1, got {value!r}")


_RANKING_WEIGHT_KEYS = ("metacritic_weight", "playtime_weight", "linux_weight")


def _validate_ranking_and_eligibility(config: dict) -> None:
    for section in ("ranking", "eligibility"):
        if section in config and not isinstance(config[section], dict):
            raise ConfigError(f"[{section}] must be a table, got {config[section]!r}")
    ranking = config.get("ranking", {})
    for key in _RANKING_WEIGHT_KEYS:
        if key not in ranking:
            continue
        value = ranking[key]
        name = f"ranking.{key}"
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{name} must be a number, got {value!r}")
        if not math.isfinite(value) or not (value >= 0):
            raise ConfigError(f"{name} must be finite and >= 0, got {value!r}")
    eligibility = config.get("eligibility", {})
    if "minimum_play_hours" in eligibility:
        value = eligibility["minimum_play_hours"]
        name = "eligibility.minimum_play_hours"
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{name} must be a number, got {value!r}")
        if not math.isfinite(value):
            raise ConfigError(f"{name} must be finite, got {value!r}")


_PROFILE_NAMES = ("", "helix", "steamdeck")
_DECK_COMPATIBILITY = ("VERIFIED", "PLAYABLE")
_DECK_NUMBERS = {
    "minimum_critic_score": (lambda v: 0 <= v <= 100, "between 0 and 100"),
    "maximum_install_gib": (lambda v: v > 0, "> 0"),
    "critic_weight": (lambda v: v >= 0, ">= 0"),
    "size_weight": (lambda v: v >= 0, ">= 0"),
}


def _validate_deck_and_machine(config: dict) -> None:
    if "machine" in config:
        machine = config["machine"]
        if not isinstance(machine, dict):
            raise ConfigError(f"[machine] must be a table, got {machine!r}")
        if "profile" in machine:
            profile = machine["profile"]
            if not isinstance(profile, str) or profile.lower() not in _PROFILE_NAMES:
                raise ConfigError(
                    "machine.profile must be one of "
                    f"{', '.join(repr(p) for p in _PROFILE_NAMES)}, got {profile!r}"
                )
    if "deck" not in config:
        return
    deck = config["deck"]
    if not isinstance(deck, dict):
        raise ConfigError(f"[deck] must be a table, got {deck!r}")
    for key, (check, description) in _DECK_NUMBERS.items():
        if key not in deck:
            continue
        value = deck[key]
        name = f"deck.{key}"
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{name} must be a number, got {value!r}")
        try:
            finite = math.isfinite(value)
        except OverflowError:
            finite = False
        if not finite:
            raise ConfigError(f"{name} must be finite, got {value!r}")
        if not check(value):
            raise ConfigError(f"{name} must be {description}, got {value!r}")
    if "required_compatibility" in deck:
        value = deck["required_compatibility"]
        if not isinstance(value, str) or value.upper() not in _DECK_COMPATIBILITY:
            raise ConfigError(
                "deck.required_compatibility must be one of "
                f"{', '.join(_DECK_COMPATIBILITY)}, got {value!r}"
            )
    if "require_full_controller" in deck and not isinstance(
        deck["require_full_controller"], bool
    ):
        raise ConfigError(
            "deck.require_full_controller must be a boolean, got "
            f"{deck['require_full_controller']!r}"
        )


def validate_config(config: dict) -> dict:
    balance = config.get("balance")
    if not isinstance(balance, dict):
        raise ConfigError("config is missing the [balance] table")
    for key in _RESERVE_KEYS:
        if key not in balance:
            raise ConfigError(f"balance.{key} is missing")
        value = balance[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(
                f"balance.{key} must be a number, got {value!r}"
            )
        if not (0 <= value < 1):  # NaN fails this comparison too
            raise ConfigError(
                f"balance.{key} must satisfy 0 <= value < 1, got {value!r}"
            )
    reserve = balance.get("reserve_gib", {})
    if not isinstance(reserve, dict):
        raise ConfigError(f"[balance.reserve_gib] must be a table, got {reserve!r}")
    for role, value in reserve.items():
        if role != "NVME" and not re.fullmatch(r"SSD_[A-Z0-9]+", role):
            raise ConfigError(f"balance.reserve_gib.{role}: unknown drive role (NVME or SSD_<letter>)")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (value >= 0):
            raise ConfigError(f"balance.reserve_gib.{role} must be a number >= 0, got {value!r}")
        if not _is_finite(value):
            raise ConfigError(f"balance.reserve_gib.{role} must be finite, got {value!r}")
    workspaces = balance.get("reserve_workspace", {})
    if not isinstance(workspaces, dict):
        raise ConfigError(f"[balance.reserve_workspace] must be a table, got {workspaces!r}")
    for role, value in workspaces.items():
        if role not in reserve:
            raise ConfigError(f"balance.reserve_workspace.{role} has no matching balance.reserve_gib.{role}")
        if not isinstance(value, str) or not value.startswith("/"):
            raise ConfigError(f"balance.reserve_workspace.{role} must be an absolute path, got {value!r}")
    _validate_budgets(config)
    _validate_runtime_settings(config)
    _validate_ranking_and_eligibility(config)
    _validate_deck_and_machine(config)
    return config


def load_config(path: Path) -> dict:
    with path.open("rb") as handle:
        return validate_config(tomllib.load(handle))


class ConfigError(ValueError):
    """Raised when a configuration file contains an invalid entry."""


def _validate_override(appid: int, value: object) -> None:
    if not isinstance(value, dict):
        raise ConfigError(f"overrides appid {appid}: entry must be a table")
    if "protect" in value and not isinstance(value["protect"], bool):
        raise ConfigError(f"overrides appid {appid}: 'protect' must be a boolean")
    if "dependents" in value:
        names = value["dependents"]
        if not isinstance(names, list) or not names or not all(isinstance(n, str) and n.strip() for n in names):
            raise ConfigError(f"overrides appid {appid}: 'dependents' must be a non-empty list of Ham names")
    if "exclude" in value and not isinstance(value["exclude"], bool):
        raise ConfigError(f"overrides appid {appid}: 'exclude' must be a boolean")
    if "size_gib" in value:
        size = value["size_gib"]
        if isinstance(size, bool) or not isinstance(size, (int, float)) or not size > 0:
            raise ConfigError(
                f"overrides appid {appid}: 'size_gib' must be a number greater than 0"
            )
        if not _is_finite(size):
            raise ConfigError(f"overrides appid {appid}: 'size_gib' must be finite")
    if "force_tier" in value:
        tier = value["force_tier"]
        if not isinstance(tier, str) or not (
            tier.upper() == "NVME" or tier.upper().startswith("SSD")
        ):
            raise ConfigError(
                f"overrides appid {appid}: 'force_tier' must be NVME or start with SSD"
            )
    if "io_sensitivity" in value:
        sens = value["io_sensitivity"]
        if not isinstance(sens, str) or sens.upper() not in {"LOW", "MEDIUM", "HIGH"}:
            raise ConfigError(
                f"overrides appid {appid}: 'io_sensitivity' must be LOW, MEDIUM or HIGH"
            )
    _validate_choices(appid, value)


_CHOICE_KEYS = {
    "eligibility": {"ELIGIBLE", "UNCERTAIN", "DEAD", "LINUX_UNPLAYABLE", "REDUNDANT"},
    "eligibility_confidence": {"HIGH", "MEDIUM", "LOW", "UNCERTAIN"},
    "linux_compatibility": {"UNPLAYABLE", "UNCERTAIN", "PLAYABLE"},
    "edition_decision": {"REDUNDANT", "UNCERTAIN", "KEEP_CANONICAL", "KEEP_DISTINCT"},
}


def _validate_choices(appid: int, value: dict) -> None:
    for key, allowed in _CHOICE_KEYS.items():
        if key not in value:
            continue
        item = value[key]
        if not isinstance(item, str) or item.upper() not in allowed:
            raise ConfigError(
                f"overrides appid {appid}: {key!r} must be one of "
                f"{', '.join(sorted(allowed))}"
            )


def load_overrides(path: Path) -> dict[int, dict]:
    if not path.exists():
        return {}
    with path.open("rb") as handle:
        raw = tomllib.load(handle).get("appid", {})
    if not isinstance(raw, dict):
        raise ConfigError("overrides: 'appid' must be a table")
    result: dict[int, dict] = {}
    for key, value in raw.items():
        try:
            appid = int(key)
        except (TypeError, ValueError):
            raise ConfigError(f"overrides: appid key {key!r} is not an integer") from None
        if appid <= 0:
            raise ConfigError(f"overrides: appid key {key!r} must be a positive integer")
        _validate_override(appid, value)
        result[appid] = value
    return result
