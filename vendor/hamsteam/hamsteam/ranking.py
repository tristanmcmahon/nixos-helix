from __future__ import annotations


def base_priority(row: dict) -> float:
    score = row.get("desirability_score")
    engagement = float(row.get("engagement_priority") or 0.0)
    return float(score) if score is not None else engagement * .85


def decision_priority(row: dict) -> float:
    # Steam Deck rows carry a profile-specific utility that deliberately ignores
    # Helix's Linux/playtime weighting. Other machines never populate this field.
    deck_value = row.get("deck_priority")
    if deck_value is not None:
        return float(deck_value)
    value = row.get("install_priority")
    return float(value) if value is not None else base_priority(row)
