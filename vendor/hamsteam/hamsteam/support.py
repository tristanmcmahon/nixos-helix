from __future__ import annotations


STEAM_SUPPORT_APPIDS = {
    228980,   # Steamworks Common Redistributables
    1070560,  # Steam Linux Runtime 1.0 (scout)
    1161040,  # Proton BattlEye Runtime
    1391110,  # Steam Linux Runtime 2.0 (soldier)
    1493710,  # Proton Experimental
    1628350,  # Steam Linux Runtime 3.0 (sniper)
    1826330,  # Proton EasyAntiCheat Runtime
    4183110,  # Steam Linux Runtime 4.0
}


def is_steam_support_component(appid: int, name: str | None) -> bool:
    if int(appid) in STEAM_SUPPORT_APPIDS:
        return True
    lowered = str(name or "").lower()
    return (
        lowered == "steamworks common redistributables"
        or lowered.startswith("steam linux runtime")
        or lowered.startswith("proton ") and lowered.endswith(" runtime")
        or lowered in {"proton experimental", "proton hotfix"}
        or lowered.startswith("proton ") and lowered[7:8].isdigit()
    )
