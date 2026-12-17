#!/usr/bin/env python3

import configparser
import importlib.util
import json
import pathlib
import sys
import tempfile
import subprocess
import xml.etree.ElementTree as element_tree

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
SPEC = importlib.util.spec_from_file_location("theme_settings", ROOT / "scripts/apply-theme-settings.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

# Render the whole family once from palettes.nix; Fern assets are checked below.
GENERATED_DIRECTORY = tempfile.TemporaryDirectory()
generated = pathlib.Path(GENERATED_DIRECTORY.name)
palettes_json = generated / "palettes.json"
palettes_json.write_bytes(
    subprocess.run(
        ["nix-instantiate", "--eval", "--strict", "--json", str(ROOT / "config/theme/palettes.nix")],
        check=True,
        capture_output=True,
    ).stdout
)
subprocess.run(
    [sys.executable, str(ROOT / "scripts/generate-theme-family.py"), str(palettes_json), str(ROOT / "config/theme"), str(generated / "out")],
    check=True,
)
generated = generated / "out"
fern = generated / "fern"

colors_path = fern / "HelixGraphiteFern.colors"
colors = configparser.ConfigParser()
colors.optionxform = str
colors.read(colors_path)
required_groups = {
    "ColorEffects:Disabled",
    "ColorEffects:Inactive",
    "Colors:Button",
    "Colors:Complementary",
    "Colors:Header",
    "Colors:Selection",
    "Colors:Tooltip",
    "Colors:View",
    "Colors:Window",
    "General",
    "WM",
}
assert required_groups.issubset(colors.sections())
for section in colors.sections():
    for key, value in colors[section].items():
        if key.startswith(("Background", "Decoration", "Foreground")) or key.endswith(
            ("Background", "Blend", "Foreground")
        ):
            channels = value.split(",")
            assert len(channels) == 3 and all(0 <= int(channel) <= 255 for channel in channels)
assert colors["Colors:Window"]["BackgroundNormal"] == "24,28,25"
assert colors["Colors:View"]["BackgroundNormal"] == "11,13,12"
assert colors["Colors:Selection"]["BackgroundNormal"] == "49,94,62"

wallpaper = fern / "wallpaper.svg"
element_tree.parse(wallpaper)
wallpaper_text = wallpaper.read_text(encoding="utf-8")
assert "http://www.w3.org/2000/svg" in wallpaper_text
assert "href=" not in wallpaper_text and "url(http" not in wallpaper_text

for gtk_version in ("3.0", "4.0"):
    gtk_settings = configparser.ConfigParser()
    gtk_settings.read(ROOT / f"config/theme/gtk-{gtk_version}-settings.ini")
    assert gtk_settings["Settings"]["gtk-theme-name"] == "Breeze-Dark"
    assert gtk_settings["Settings"]["gtk-application-prefer-dark-theme"] == "true"

fuzzel = configparser.ConfigParser()
fuzzel.read(fern / "fuzzel.ini")
assert {"main", "colors", "border"}.issubset(fuzzel.sections())
for key in ("background", "text", "input", "selection", "border"):
    assert len(fuzzel["colors"][key]) == 8

steam = (fern / "steam.css").read_text(encoding="utf-8")
assert steam.count("{") == steam.count("}")
for value in ("11, 13, 12", "24, 28, 25", "35, 40, 36", "103, 184, 122"):
    assert value in steam

theme_module = (ROOT / "desktop/theme.nix").read_text(encoding="utf-8")
assert "Exec=${helixTheme}/bin/helix-theme random" in theme_module
assert "Usage: helix-theme {list|current|random|" in theme_module
greeter_package = (ROOT / "packages/helix-greeter-presentation.nix").read_text(encoding="utf-8")
assert "showClock=false" in greeter_package
assert "(lib.hiPrio greeterPresentation)" in theme_module
assert "--key alwaysShowClock --type bool false" in theme_module
assert "--key showMediaControls --type bool false" in theme_module
assert '--key Image "file://$source/lockscreen.svg"' in theme_module

# Every theme renders complete, parseable assets.
names = ("fern", "petrol", "plum", "oxide", "amber", "rosewood", "hotdog")
for name in names:
    assets = generated / name
    assert assets.is_dir()
    assert (assets / "wallpaper.svg").is_file()
    assert (assets / "fuzzel.ini").is_file()
    assert (assets / "steam.css").is_file()
    assert (assets / "ghostty.ghostty").is_file()
    assert (assets / "zed.json").is_file()
    source_palette = json.loads(palettes_json.read_text(encoding="utf-8"))
    contract = json.loads((assets / "palette.json").read_text())
    assert contract["schemaVersion"] == 1 and contract["id"] == name
    assert contract["appearance"] == ("light" if name == "hotdog" else "dark")
    assert contract["colors"] == source_palette["base"] | {
        k: v for k, v in source_palette["themes"][name].items()
        if k not in {"name", "description", "random"}
    }
    assert (assets / "palette.css").is_file()
    ghostty = (assets / "ghostty.ghostty").read_text(encoding="utf-8")
    assert "background = " + contract["colors"]["background"] in ghostty
    assert "split-divider-color = " + contract["colors"]["border"] in ghostty
    for version in ("3.0", "4.0"):
        gtk = configparser.ConfigParser()
        gtk.read(assets / f"gtk-{version}-settings.ini")
        assert gtk.getboolean("Settings", "gtk-application-prefer-dark-theme") == (name != "hotdog")
        assert gtk["Settings"]["gtk-theme-name"] == "Breeze-Dark"
    element_tree.parse(assets / "wallpaper.svg")
    lockscreen = assets / "lockscreen.svg"
    root = element_tree.parse(lockscreen).getroot()
    assert root.get("viewBox") == "0 0 3840 2160"
    ns = {"svg": "http://www.w3.org/2000/svg"}
    assert root.find(".//svg:g[@id='helix-emblem']", ns) is not None
    assert not root.findall(".//svg:text", ns)
    assert not root.findall(".//svg:image", ns)
    svg = lockscreen.read_text(encoding="utf-8")
    assert "href=" not in svg and "url(http" not in svg
    assert json.loads(palettes_json.read_text(encoding="utf-8"))["themes"][name]["accent"] in svg
    schemes = list(assets.glob("*.colors"))
    assert len(schemes) == 1
    parsed = configparser.ConfigParser()
    parsed.optionxform = str
    parsed.read(schemes[0])
    assert required_groups.issubset(parsed.sections())
    zed_settings = json.loads((assets / "zed.json").read_text(encoding="utf-8"))
    assert zed_settings["theme"] == "One Dark"
    overrides = zed_settings["experimental.theme_overrides"]
    assert overrides["text.accent"] == overrides["terminal.ansi.green"] == overrides["success"]
    assert len(overrides["border"]) == 7 and overrides["border"].startswith("#")
    syntax = overrides["syntax"]
    assert syntax["title"]["color"] == overrides["text.accent"]
    assert syntax["keyword"]["color"] == overrides["text.accent"]
    assert syntax["emphasis.strong"]["color"] == "#E4E8E5"
# Fuzzel follows each theme rather than staying Fern.
assert "prompt=5fa8a3ff" in (generated / "petrol/fuzzel.ini").read_text(encoding="utf-8")
assert "95, 168, 163" in (generated / "petrol/steam.css").read_text(encoding="utf-8")
assert "255, 0, 0" in (generated / "hotdog/steam.css").read_text(encoding="utf-8")
# Zed follows each theme rather than staying Fern.
petrol_zed = json.loads((generated / "petrol/zed.json").read_text(encoding="utf-8"))
assert petrol_zed["experimental.theme_overrides"]["text.accent"] == "#5FA8A3"


with tempfile.TemporaryDirectory() as temporary_directory:
    temporary = pathlib.Path(temporary_directory)
    source = ROOT / "config/theme/gtk-3.0-settings.ini"
    fixtures = {
        "absent": None,
        "settings": "[Settings]\ngtk-theme-name=Old\n",
        "settings-first": "[Settings]\nunrelated-key=preserved\n[Other]\nvalue=kept\n",
        "settings-last": "[Other]\nvalue=kept\n[Settings]\nunrelated-key=preserved\n",
        "missing-settings": "[Other]\nvalue=kept\n",
        "comments": "# retained\n[Settings]\n; retained too\nunrelated-key=preserved\n",
    }
    for name, initial in fixtures.items():
        gtk = temporary / f"{name}.ini"
        if initial is not None:
            gtk.write_text(initial, encoding="utf-8")
        MODULE.merge_ini(source, gtk)
        first_result = gtk.read_text(encoding="utf-8")
        MODULE.merge_ini(source, gtk)
        assert gtk.read_text(encoding="utf-8") == first_result
        parsed = configparser.ConfigParser()
        parsed.read(gtk)
        assert parsed["Settings"]["gtk-theme-name"] == "Breeze-Dark"
        if "unrelated-key" in first_result:
            assert parsed["Settings"]["unrelated-key"] == "preserved"
        if "[Other]" in first_result:
            assert parsed["Other"]["value"] == "kept"
        assert first_result.count("[Settings]") == 1

    malformed = temporary / "malformed.ini"
    malformed_text = "[Settings\ngtk-theme-name=Old\n"
    malformed.write_text(malformed_text, encoding="utf-8")
    try:
        MODULE.merge_ini(source, malformed)
    except ValueError:
        pass
    else:
        raise AssertionError("malformed INI was accepted")
    assert malformed.read_text(encoding="utf-8") == malformed_text

    vscode = temporary / "settings.json"
    vscode.write_text('{\n  // retain the setting value\n  "editor.fontSize": 17,\n}\n', encoding="utf-8")
    MODULE.merge_vscode(vscode)
    first_vscode_result = vscode.read_text(encoding="utf-8")
    MODULE.merge_vscode(vscode)
    assert vscode.read_text(encoding="utf-8") == first_vscode_result
    settings = json.loads(vscode.read_text(encoding="utf-8"))
    assert settings["editor.fontSize"] == 17
    assert settings["workbench.colorTheme"] == "Default Dark Modern"
    assert settings["workbench.colorCustomizations"]["editor.background"] == "#0B0D0C"
    assert settings["workbench.colorCustomizations"]["sideBar.background"] == "#232824"

    zed_source = generated / "petrol/zed.json"
    zed_destination = temporary / "zed-settings.json"
    zed_destination.write_text(
        '{\n  // kept\n  "agent_servers": {"Claude Code": {"type": "custom"}},\n'
        '  "experimental.theme_overrides": {"unrelated.key": "#000000"},\n}\n',
        encoding="utf-8",
    )
    MODULE.merge_zed(zed_source, zed_destination)
    first_zed_result = zed_destination.read_text(encoding="utf-8")
    MODULE.merge_zed(zed_source, zed_destination)
    assert zed_destination.read_text(encoding="utf-8") == first_zed_result
    zed_settings = json.loads(zed_destination.read_text(encoding="utf-8"))
    assert zed_settings["agent_servers"] == {"Claude Code": {"type": "custom"}}
    assert zed_settings["theme"] == "One Dark"
    assert zed_settings["experimental.theme_overrides"]["text.accent"] == "#5FA8A3"
    assert zed_settings["experimental.theme_overrides"]["unrelated.key"] == "#000000"

print("Theme settings merge fixtures passed.")

# Appearance contract, publication, recovery and read-only drift fixtures.
AUTH_SPEC = importlib.util.spec_from_file_location(
    "appearance_authority", ROOT / "scripts/appearance-authority.py"
)
AUTH = importlib.util.module_from_spec(AUTH_SPEC)
AUTH_SPEC.loader.exec_module(AUTH)
FIREFOX_SPEC = importlib.util.spec_from_file_location(
    "firefox_host", ROOT / "config/theme/firefox/host.py"
)
FIREFOX = importlib.util.module_from_spec(FIREFOX_SPEC)
FIREFOX_SPEC.loader.exec_module(FIREFOX)
for name in names:
    contract = AUTH.read_contract(generated / name, name)
    assert contract["id"] == name
    mapping = FIREFOX.theme_from_palette(contract)["colors"]
    assert mapping["tab_line"] == contract["colors"]["accent"]
    assert mapping["frame"] == contract["colors"]["background"]
    assert mapping["toolbar"] == contract["colors"]["surface"]
    if name != "hotdog":
        assert mapping == {key: contract["colors"][role] for key, role in FIREFOX.ROLES.items()}
    else:
        assert mapping["toolbar_text"] == contract["colors"]["background"]
assert AUTH.portal_scheme("v u 1") == 1
assert AUTH.portal_scheme("v v u 2") == 2
assert AUTH.portal_scheme("v s 1") is None
assert AUTH.portal_accent("v (ddd) 0.2 0.4 0.6") == (51, 102, 153)
assert AUTH.portal_accent("v v (ddd) 0.2 0.4 0.6") == (51, 102, 153)
assert AUTH.portal_accent("v (ddd) 2 0 0") is None
assert AUTH.kde_portal_scheme("#181C19") == 1
assert AUTH.kde_portal_scheme("#FFFF00") == 2
with tempfile.TemporaryDirectory() as directory:
    root = pathlib.Path(directory)
    config, state = root / "config", root / "state"
    source = generated / "petrol"
    cmd = [sys.executable, str(ROOT / "scripts/appearance-authority.py"),
           "--config", str(config), "--state", str(state),
           "--themes", str(generated)]
    subprocess.run(cmd + ["begin", "petrol"], check=True)
    assert (state / "theme-pending").exists()
    for version in ("3.0", "4.0"):
        MODULE.merge_ini(source / f"gtk-{version}-settings.ini",
                         config / f"gtk-{version}/settings.ini")
    MODULE.merge_zed(source / "zed.json", config / "zed/settings.json")
    AUTH.atomic_text(config / "ghostty/profile.ghostty", (source / "ghostty.ghostty").read_text())
    AUTH.atomic_text(config / "AdwSteamGtk/custom.css", (source / "steam.css").read_text())
    assert AUTH.result(AUTH.inspect(config, state, generated, False)) == 1
    subprocess.run(cmd + ["publish", "petrol"], check=True)
    assert not (state / "theme-pending").exists()
    assert (config / "helix/theme/current").resolve() == source.resolve()
    rows = AUTH.inspect(config, state, generated, False)
    assert not any(status == "FAIL" for _, status, _ in rows), rows
    assert AUTH.result(rows) == 2  # no live session, not a false pass
    # Qualify verifier semantics using the upstream portal's wire shape;
    # these are fixtures, not a live KDE session.
    palette = AUTH.read_contract(source, "petrol")["colors"]
    groups = {
        ("Colors:Window", "BackgroundNormal"): "surface",
        ("Colors:View", "BackgroundNormal"): "background",
        ("Colors:View", "ForegroundNormal"): "text",
        ("Colors:Selection", "BackgroundNormal"): "selection",
        ("Colors:Window", "DecorationFocus"): "accent",
    }
    def fake_run(*args):
        if args[0] == "kreadconfig6":
            return ",".join(map(str, AUTH.rgb(palette[groups[(args[-3], args[-1])]])))
        if args[-1] == "color-scheme":
            return "v u 1"
        if args[-1] == "accent-color":
            return "v (ddd) " + " ".join(str(v / 255) for v in AUTH.rgb(palette["selection"]))
        return None
    original_run = AUTH.run
    try:
        AUTH.run = fake_run
        assert AUTH.result(AUTH.inspect(config, state, generated, True)) == 0
        AUTH.run = lambda *args: None if args[-1] == "accent-color" else fake_run(*args)
        assert AUTH.result(AUTH.inspect(config, state, generated, True)) == 2
        AUTH.run = lambda *args: "v (ddd) 1 0 0" if args[-1] == "accent-color" else fake_run(*args)
        assert AUTH.result(AUTH.inspect(config, state, generated, True)) == 1
    finally:
        AUTH.run = original_run
    AUTH.atomic_text(config / "ghostty/profile-name", "moss\n")
    AUTH.atomic_text(config / "ghostty/profile.ghostty", "custom profile\n")
    rows = AUTH.inspect(config, state, generated, False)
    assert ("Ghostty", "OVERRIDE", "moss") in rows
    assert AUTH.result(rows) == 2
    AUTH.atomic_text(config / "AdwSteamGtk/custom.css", "drift")
    assert AUTH.result(AUTH.inspect(config, state, generated, False)) == 1
    subprocess.run(cmd + ["begin", "fern"], check=True)
    assert (config / "helix/theme/current").resolve() == source.resolve()
    subprocess.run(cmd + ["publish", "fern"], check=True)
    assert (config / "helix/theme/current").resolve() == (generated / "fern").resolve()

    # Real failure reproduced as a fixture: KDE's bright palette classifies
    # Hot Dog Stand as light and writes false to both GTK preference keys.
    hotdog = generated / "hotdog"
    assert subprocess.check_output(cmd + ["preference", "hotdog"], text=True).strip() == "prefer-light"
    assert subprocess.check_output(cmd + ["preference", "fern"], text=True).strip() == "prefer-dark"
    subprocess.run(cmd + ["begin", "hotdog"], check=True)
    for version in ("3.0", "4.0"):
        MODULE.merge_ini(hotdog / f"gtk-{version}-settings.ini", config / f"gtk-{version}/settings.ini")
    MODULE.merge_zed(hotdog / "zed.json", config / "zed/settings.json")
    AUTH.atomic_text(config / "AdwSteamGtk/custom.css", (hotdog / "steam.css").read_text())
    subprocess.run(cmd + ["publish", "hotdog"], check=True)
    rows = AUTH.inspect(config, state, generated, False)
    assert not any(status == "FAIL" for _, status, _ in rows), rows
    for version in ("3.0", "4.0"):
        path = config / f"gtk-{version}/settings.ini"
        AUTH.atomic_text(path, path.read_text().replace("=false", "=true"))
    rows = AUTH.inspect(config, state, generated, False)
    assert {name for name, status, _ in rows if status == "FAIL"} == {"GTK 3.0", "GTK 4.0"}
    # Recovery to a civilised palette must restore true, not leave stale light.
    subprocess.run(cmd + ["begin", "petrol"], check=True)
    for version in ("3.0", "4.0"):
        MODULE.merge_ini(source / f"gtk-{version}-settings.ini", config / f"gtk-{version}/settings.ini")
    MODULE.merge_zed(source / "zed.json", config / "zed/settings.json")
    AUTH.atomic_text(config / "AdwSteamGtk/custom.css", (source / "steam.css").read_text())
    subprocess.run(cmd + ["publish", "petrol"], check=True)
    rows = AUTH.inspect(config, state, generated, False)
    assert not any(status == "FAIL" for _, status, _ in rows), rows

with tempfile.TemporaryDirectory() as directory:
    second = pathlib.Path(directory)
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/generate-theme-family.py"), str(palettes_json),
         str(ROOT / "config/theme"), str(second)], check=True
    )
    for name in names:
        for filename in ("palette.json", "palette.css", "gtk-3.0-settings.ini", "gtk-4.0-settings.ini"):
            assert (second / name / filename).read_bytes() == (generated / name / filename).read_bytes()

print("Appearance Authority fixtures passed.")
