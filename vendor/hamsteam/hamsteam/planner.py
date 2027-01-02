from __future__ import annotations

import datetime as dt
import html
import math
import re

from .benchmark import relative_advantage
from .compatibility import evaluate as evaluate_compatibility
from .ranking import base_priority
from .support import is_steam_support_component

GIB = 1024 ** 3

DECK_CATEGORIES = {
    0: "UNKNOWN",
    1: "UNSUPPORTED",
    2: "PLAYABLE",
    3: "VERIFIED",
}


def _steamdeck_profile(config: dict) -> bool:
    return str(config.get("machine", {}).get("profile", "")).lower() == "steamdeck"


def _deck_fitness_ceiling(critic_weight: float, size_weight: float,
                          minimum_critic: float) -> float:
    """Lowest priority any ELIGIBLE title can score, with a safety margin.

    An INELIGIBLE/UNCERTAIN title's fitness is scaled strictly below this so it never
    outranks an eligible one for retention, no matter how configuration weights move.
    """
    total_weight = critic_weight + size_weight
    if total_weight <= 0:
        return 0.9 * minimum_critic
    return 0.9 * (critic_weight * minimum_critic) / total_weight


def _deck_fitness(rating: str, controller: str, critic_score: float | None,
                  size_gib: float | None, maximum_size: float, ceiling: float) -> float:
    """Best-effort Deck fitness for a title that fails strict auto-select.

    Used only to order capacity eviction among already-installed titles: a title that
    fits this profile poorly (large, unverified, no controller support) should be
    evicted before one that fits it well, even though neither clears the auto-select
    bar. Always scaled below `ceiling` so it never outranks an eligible title.
    """
    compatibility_component = {"VERIFIED": 100.0, "PLAYABLE": 50.0, "UNSUPPORTED": 0.0}.get(rating, 25.0)
    controller_component = {"full": 100.0, "partial": 40.0}.get(controller, 0.0)
    critic_component = float(critic_score) if critic_score is not None else 50.0
    if size_gib is None:
        size_component = 50.0
    else:
        size_component = max(0.0, 100.0 * (1.0 - float(size_gib) / maximum_size)) if maximum_size > 0 else 0.0
    fitness = (compatibility_component + controller_component + critic_component + size_component) / 4.0
    return round(fitness * (ceiling / 100.0), 2)


def _deck_policy(data: dict, envelope: dict, critic_score: float | None,
                 size_gib: float | None, config: dict) -> dict:
    """Evaluate the deliberately strict handheld-only selection policy."""
    cfg = config.get("deck", {})
    record = envelope.get("deck") or {}
    category = int(record.get("resolved_category") or 0)
    rating = DECK_CATEGORIES.get(category, "UNKNOWN")
    controller = str(data.get("controller_support") or "").strip().lower()
    minimum_critic = float(cfg.get("minimum_critic_score", 80.0))
    maximum_size = float(cfg.get("maximum_install_gib", 25.0))
    critic_weight = float(cfg.get("critic_weight", 0.80))
    size_weight = float(cfg.get("size_weight", 0.20))
    ineligible_ceiling = _deck_fitness_ceiling(critic_weight, size_weight, minimum_critic)
    fitness = _deck_fitness(rating, controller, critic_score, size_gib, maximum_size, ineligible_ceiling)

    result = {
        "deck_compatibility_category": category,
        "deck_compatibility": rating,
        "deck_compatibility_source": record.get("source", ""),
        "controller_support": controller.upper() if controller else "UNKNOWN",
        "deck_policy_state": "ELIGIBLE",
        "deck_policy_reason": "",
        "deck_priority": None,
        "deck_size_efficiency_score": None,
    }

    if not record.get("success") or rating == "UNKNOWN":
        result["deck_policy_state"] = "UNCERTAIN"
        result["deck_policy_reason"] = "Valve Steam Deck compatibility result is unavailable."
        result["deck_priority"] = fitness
        return result

    required = str(cfg.get("required_compatibility", "VERIFIED")).upper()
    if required == "VERIFIED" and rating != "VERIFIED":
        result["deck_policy_state"] = "INELIGIBLE"
        result["deck_policy_reason"] = f"Steam Deck rating is {rating}; this profile requires VERIFIED."
        result["deck_priority"] = fitness
        return result

    if required == "PLAYABLE" and rating not in ("PLAYABLE", "VERIFIED"):
        result["deck_policy_state"] = "INELIGIBLE"
        result["deck_policy_reason"] = (
            f"Steam Deck rating is {rating}; this profile requires PLAYABLE or better."
        )
        result["deck_priority"] = fitness
        return result

    if bool(cfg.get("require_full_controller", True)) and controller != "full":
        result["deck_policy_state"] = "INELIGIBLE"
        result["deck_policy_reason"] = (
            f"Steam controller support is {controller or 'unknown'}; full controller support is required."
        )
        result["deck_priority"] = fitness
        return result

    if critic_score is None:
        result["deck_policy_state"] = "UNCERTAIN"
        result["deck_policy_reason"] = "No verified critic score is available yet."
        result["deck_priority"] = fitness
        return result

    if float(critic_score) < minimum_critic:
        result["deck_policy_state"] = "INELIGIBLE"
        result["deck_policy_reason"] = (
            f"Critic score {float(critic_score):.0f} is below the Deck floor of {minimum_critic:.0f}."
        )
        result["deck_priority"] = fitness
        return result

    if size_gib is None:
        result["deck_policy_state"] = "UNCERTAIN"
        result["deck_policy_reason"] = "Install size is unknown."
        result["deck_priority"] = fitness
        return result

    if float(size_gib) > maximum_size:
        result["deck_policy_state"] = "INELIGIBLE"
        result["deck_policy_reason"] = (
            f"Install size {float(size_gib):.1f} GiB exceeds the Deck ceiling of {maximum_size:.1f} GiB."
        )
        result["deck_priority"] = fitness
        return result

    size_score = max(0.0, 100.0 * (1.0 - float(size_gib) / maximum_size))
    total_weight = critic_weight + size_weight
    if total_weight <= 0:
        critic_weight, size_weight, total_weight = 0.80, 0.20, 1.0
    priority = (
        critic_weight * float(critic_score) + size_weight * size_score
    ) / total_weight

    result["deck_size_efficiency_score"] = round(size_score, 2)
    result["deck_priority"] = round(priority, 2)
    result["deck_policy_reason"] = (
        f"Verified, full controller support, critic {float(critic_score):.0f}, "
        f"{float(size_gib):.1f} GiB."
    )
    return result


def requirement_size(data: dict) -> float | None:
    req = data.get("pc_requirements") or {}
    if not isinstance(req, dict): return None
    text = html.unescape(" ".join(str(req.get(k, "")) for k in ("minimum", "recommended")))
    text = re.sub("<[^>]+>", " ", text)
    matches = re.findall(r'(?:Storage|Hard Drive|Hard Disk(?: Space)?)\s*:?\s*([\d.,]+)\s*(TB|GB|MB)', text, re.I)
    sizes = []
    for number, unit in matches:
        try: value = float(number.replace(",", "."))
        except ValueError: continue
        sizes.append(value*1024 if unit.upper()=="TB" else value/1024 if unit.upper()=="MB" else value)
    return max(sizes) if sizes else None


def io_model(data: dict, size_gib: float | None, benchmark: dict) -> tuple[float, str, str, str]:
    text = " ".join([data.get("name", ""), data.get("short_description", ""),
                     " ".join(x.get("description", "") for x in data.get("genres") or [])]).lower()
    score = 0.0; evidence = []
    if size_gib is not None:
        if size_gib >= 100: score += 3; evidence.append("very large asset footprint")
        elif size_gib >= 50: score += 2; evidence.append("large asset footprint")
        elif size_gib >= 20: score += 1; evidence.append("moderate asset footprint")
        elif size_gib < 5: score -= 3; evidence.append("small install")
    if any(term in text for term in ("open world", "seamless", "vast world", "explore a world")):
        score += 2; evidence.append("description indicates traversal/streaming")
    if any(term in text for term in ("turn-based", "card game", "2d", "pixel", "retro")):
        score -= 2; evidence.append("workload normally biased to SATA")
    release = (data.get("release_date") or {}).get("date", "")
    years = [int(x) for x in re.findall(r'\b(20\d\d|19\d\d)\b', release)]
    if years and years[-1] >= 2020 and (size_gib or 0) >= 20:
        score += 1; evidence.append("modern large title")
    elif years and years[-1] < 2013:
        score -= 1; evidence.append("older engine generation")
    advantage = relative_advantage(benchmark)
    if advantage["confidence"] == "HIGH" and advantage["latency_ratio"] < .75:
        score += .5; evidence.append("measured NVMe latency advantage is material")
    sensitivity = "HIGH" if score >= 5 else "MEDIUM" if score >= 3 else "LOW"
    confidence = "MEDIUM" if len(evidence) >= 2 else "LOW"
    return round(score, 2), sensitivity, confidence, "; ".join(evidence) or "insufficient workload evidence; SATA default"


def build_rows(steam: dict, metadata: dict[int, dict], config: dict, overrides: dict[int, dict], benchmark: dict,
               critics: dict[int,dict] | None=None,
               compatibility: dict[int,dict] | None=None) -> list[dict]:
    critics=critics or {}
    compatibility=compatibility or {}
    local = {}
    for account in steam["accounts"]:
        for appid, record in account["apps"].items():
            current = local.get(appid)
            if not current or record["minutes"] > current["minutes"]: local[appid] = record
    # A live manifest is authoritative even if this account has no historical
    # playtime row. Balance must still audit every installed title.
    for appid in steam.get("installed", {}):
        local.setdefault(appid, {"minutes": 0, "last_played": 0})
    maximum = max(1.0, max((r["minutes"]/60 for r in local.values()), default=0.0))
    rows = []
    for appid, play in sorted(local.items()):
        envelope = metadata.get(appid) or {}; data = envelope.get("data") or {}; override = overrides.get(appid, {})
        install = steam["installed"].get(appid)
        name = override.get("name") or data.get("name") or (install or {}).get("name") or f"Unknown App {appid}"
        support_component = is_steam_support_component(appid, name)
        hours = play["minutes"]/60
        mc = (data.get("metacritic") or {}).get("score")
        external=critics.get(appid) if mc is None else None
        critic_score=mc if mc is not None else (external or {}).get("score")
        critic_source="steam_metacritic" if mc is not None else (external or {}).get("source","")
        critic_confidence="HIGH" if mc is not None else (external or {}).get("confidence","MISSING")
        if install:
            size = install["size_bytes"]/GIB; size_confidence = "HIGH (manifest SizeOnDisk)"
            size_source = "local appmanifest SizeOnDisk"
        elif "size_gib" in override:
            size=float(override["size_gib"]); size_confidence=override.get("size_confidence","MEDIUM (explicit override)")
            size_source=override.get("size_source", "overrides.toml")
        else:
            size = requirement_size(data); size_confidence = "MEDIUM (App-ID Store requirement)" if size is not None else "MISSING"
            size_source = envelope.get("source", "") if size is not None else ""
        engagement = math.log1p(hours)/math.log1p(maximum)
        desirability = None if critic_score is None else 100*(config["ranking"]["metacritic_weight"]*critic_score/100 + config["ranking"]["playtime_weight"]*engagement)
        linux = evaluate_compatibility(data, override, compatibility.get(appid))
        provisional = {
            "desirability_score": round(desirability, 2) if desirability is not None else None,
            "engagement_priority": round(100*engagement, 2),
        }
        linux_weight = float(config.get("ranking", {}).get("linux_weight", .20))
        linux_adjustment = (float(linux["linux_compatibility_score"]) - 50.0) * linux_weight
        install_priority = max(0.0, min(100.0, base_priority(provisional) + linux_adjustment))
        deck = _deck_policy(data, envelope, critic_score, size, config) if _steamdeck_profile(config) else {
            "deck_compatibility_category": 0,
            "deck_compatibility": "",
            "deck_compatibility_source": "",
            "controller_support": str(data.get("controller_support") or "").upper(),
            "deck_policy_state": "",
            "deck_policy_reason": "",
            "deck_priority": None,
            "deck_size_efficiency_score": None,
        }
        if _steamdeck_profile(config) and deck["deck_priority"] is not None:
            install_priority = float(deck["deck_priority"])
        io_score, io_sensitivity, io_confidence, io_evidence = io_model(data, size, benchmark)
        if "io_sensitivity" in override:
            io_sensitivity=str(override["io_sensitivity"]).strip().upper()
            io_confidence=str(override.get("io_confidence", "MEDIUM")).strip().upper()
            io_score=max(io_score, 5.0 if io_sensitivity=="HIGH" else 3.0 if io_sensitivity=="MEDIUM" else io_score)
            io_evidence=(io_evidence+"; override: "+override.get("reason", "explicit title knowledge")).strip("; ")
        ownership = "HIGH" if install else "MEDIUM" if data else "LOW"
        ownership_reason = "installed manifest + account record" if install else "historical account record + App-ID metadata" if data else "historical account record only"
        row = {"appid":appid,"name":name,"play_hours":round(hours,2),"playtime_confidence":"HIGH",
               "ownership_confidence":ownership,"ownership_reason":ownership_reason,
               "last_played":dt.datetime.fromtimestamp(play["last_played"],dt.timezone.utc).isoformat() if play["last_played"]>86400 else "",
               "metacritic":mc,"metacritic_source":envelope.get("source","") if mc is not None else "",
               "metacritic_confidence":"HIGH (App-ID match)" if mc is not None else "MISSING / NO METACRITIC",
               "critic_score":critic_score,"critic_source":critic_source,"critic_confidence":critic_confidence,
               "critic_url_or_identifier":"Steam Store App-ID metadata" if mc is not None else (external or {}).get("url_or_identifier",""),
               "critic_platform":"PC" if mc is not None else (external or {}).get("platform",""),
               "critic_match_reason":"Steam App-ID canonical match" if mc is not None else (external or {}).get("match_reason",""),
               "engagement_priority":round(100*engagement,2),"desirability_score":round(desirability,2) if desirability is not None else None,
               "install_priority":round(install_priority,2),"linux_priority_adjustment":round(linux_adjustment,2),
               **linux, **deck,
               "size_gib":round(size,2) if size is not None else None,"size_confidence":size_confidence,"size_source":size_source,
               "currently_installed":bool(install),"current_library":install["library"] if install else "",
               "manifest":install["manifest"] if install else "","install_dir":install["install_dir"] if install else "",
               "io_score":io_score,"io_sensitivity":io_sensitivity,"io_confidence":io_confidence,"io_evidence":io_evidence,
               "override_applied":bool(override),"steam_support_component":support_component,
               "candidate_status":"","proposed_tier":"","migration_action":"","placement_reason":""}
        if support_component:
            row["candidate_status"]="EXCLUDED STEAM SUPPORT COMPONENT"
            row["placement_reason"]="Steam-managed runtime or shared support package; not a game or allocator candidate."
        elif _steamdeck_profile(config) and row["deck_policy_state"] == "INELIGIBLE":
            row["candidate_status"]="EXCLUDED STEAM DECK POLICY"
            row["placement_reason"]=row["deck_policy_reason"]
        elif _steamdeck_profile(config) and row["deck_policy_state"] == "UNCERTAIN":
            row["candidate_status"]="MANUAL REVIEW — STEAM DECK DATA"
            row["placement_reason"]=row["deck_policy_reason"]
        elif hours <= config["eligibility"]["minimum_play_hours"]:
            row["candidate_status"]="EXCLUDED <=10H"
        elif override.get("exclude"):
            row["candidate_status"]="EXCLUDED NON-GAME"; row["placement_reason"]=override.get("reason", "explicit exclusion")
        elif size is None:
            row["candidate_status"]="MANUAL REVIEW — SIZE MISSING"
        elif (row["linux_compatibility_score"] <= 20 and
              row["linux_compatibility_confidence"] in {"HIGH", "MEDIUM"}):
            # Community Borked evidence is strong enough to prevent a costly
            # automatic download, but only an explicit audited override may turn
            # an existing install into a policy-driven uninstall.
            row["candidate_status"]="MANUAL REVIEW — LINUX LIKELY UNPLAYABLE"
            row["placement_reason"]=row["linux_compatibility_evidence"]
        elif critic_score is None:
            row["candidate_status"]="RECOMMENDED — NO CRITIC SCORE"
        else:
            row["candidate_status"]="AUTO-SELECTED"
        rows.append(row)
    return rows
