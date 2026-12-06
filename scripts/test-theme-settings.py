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
