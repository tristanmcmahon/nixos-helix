#!/usr/bin/env python3
"""Publish and inspect Helix appearance, without changing unmanaged settings."""

import argparse
import configparser
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

IDS = ("fern", "petrol", "plum", "oxide", "amber", "rosewood", "hotdog")
ROLES = {
    "background", "text", "textSecondary", "textMuted", "warning", "error",
    "accent", "accentBright", "accentDeep", "selection", "surface",
    "surfaceRaised", "surfaceHover", "border",
}


def load_merge_helper():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(
        "theme_settings", pathlib.Path(__file__).with_name("apply-theme-settings.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def atomic_text(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        pathlib.Path(name).unlink(missing_ok=True)


def atomic_link(path, target):
    path.parent.mkdir(parents=True, exist_ok=True)
    # A private temporary directory avoids races with predictable symlink names.
    with tempfile.TemporaryDirectory(prefix=".publish-", dir=path.parent) as tmp:
        link = pathlib.Path(tmp) / "current"
        link.symlink_to(target)
        os.replace(link, path)


def read_contract(source, selected):
    value = json.loads((source / "palette.json").read_text())
    if (value["schemaVersion"] != 1 or value["id"] != selected
            or value["appearance"] not in ("dark", "light") or set(value["colors"]) != ROLES
            or not all(isinstance(v, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", v)
                       for v in value["colors"].values())):
        raise ValueError("invalid palette contract")
    expected_dark = kde_portal_scheme(value["colors"]["surface"]) == 1
    if value["appearance"] != ("dark" if expected_dark else "light"):
        raise ValueError("palette appearance disagrees with native classification")
    for version in ("3.0", "4.0"):
        gtk = configparser.ConfigParser(interpolation=None)
        gtk.read_string((source / f"gtk-{version}-settings.ini").read_text())
        if gtk.getboolean("Settings", "gtk-application-prefer-dark-theme") != expected_dark:
            raise ValueError(f"GTK {version} preference disagrees with palette")
    css = (source / "palette.css").read_text()
    for role, value_color in value["colors"].items():
        key = re.sub(r"([A-Z])", lambda m: "-" + m[1].lower(), role)
        if f"--helix-{key}: {value_color};" not in css:
            raise ValueError(f"CSS role mismatch: {role}")
    return value


def run(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=3)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def portal(key):
    args = ("busctl", "--user", "call", "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop", "org.freedesktop.portal.Settings")
    value = run(*args, "ReadOne", "ss", "org.freedesktop.appearance", key)
    if value is None:
        value = run(*args, "Read", "ss", "org.freedesktop.appearance", key)
    return value


def portal_scheme(value):
    match = re.fullmatch(r"(?:v\s+)+u\s+([012])", value or "")
    return int(match[1]) if match else None


def portal_accent(value):
    match = re.fullmatch(r"(?:v\s+)+\(ddd\)\s+(\S+)\s+(\S+)\s+(\S+)", value or "")
    if not match:
        return None
    try:
        rgb = tuple(float(v) for v in match.groups())
        if not all(0 <= v <= 1 for v in rgb):
            return None
        return tuple(round(v * 255) for v in rgb)
    except ValueError:
        return None


def rgb(value):
    return tuple(int(value[i:i+2], 16) for i in (1, 3, 5))


def kde_portal_scheme(surface):
    # KDE's implementation classifies QApplication::palette().window()
    # with Qt qGray and threshold 192. Hot Dog Stand is an intentional exception.
    r, g, b = rgb(surface)
    return 1 if (11*r + 16*g + 5*b)//32 < 192 else 2


def inspect(config, state, themes, live):
    rows = []

    def record(name, status, detail=""):
        rows.append((name, status, detail))

    def compare(name, actual, expected):
        record(name, "PASS" if actual == expected else "FAIL",
               "" if actual == expected else f"expected {expected!s}; observed {actual!s}")

    try:
        selected = (state / "theme").read_text().strip()
        if selected not in IDS:
            raise ValueError("unknown selection")
        source = themes / selected
        contract = read_contract(source, selected)
    except (OSError, ValueError, KeyError, TypeError, configparser.Error) as error:
        record("Palette selection/contract", "FAIL", str(error))
        return rows

    record("Active selection", "PASS", selected)
    record("Palette contract", "PASS", "v1")
    pending = state / "theme-pending"
    record("Application transaction", "FAIL" if pending.exists() else "PASS",
           "interrupted or in progress; reapply to repair" if pending.exists() else "")
    current = config / "helix/theme/current"
    try:
        compare("Published palette pointer", current.resolve(strict=True), source.resolve(strict=True))
        compare("Published palette ID", read_contract(current, selected)["id"], selected)
    except (OSError, ValueError, KeyError, TypeError, configparser.Error) as error:
        record("Published assets", "FAIL", str(error))

    def file_match(name, a, b):
        try:
            record(name, "PASS" if a.read_bytes() == b.read_bytes() else "FAIL",
                   "on-disk settings only")
        except OSError as error:
            record(name, "FAIL", str(error))

    for version in ("3.0", "4.0"):
        try:
            expected = configparser.ConfigParser(interpolation=None)
            actual = configparser.ConfigParser(interpolation=None)
            expected.read_string((source / f"gtk-{version}-settings.ini").read_text())
            actual.read_string((config / f"gtk-{version}/settings.ini").read_text())
            for section in expected.sections():
                for key, value in expected[section].items():
                    if key == "gtk-application-prefer-dark-theme":
                        matches = actual.getboolean(section, key, fallback=None) == expected.getboolean(section, key)
                    else:
                        matches = actual.get(section, key, fallback=None) == value
                    if not matches:
                        raise ValueError(f"{section}.{key} differs")
            record(f"GTK {version}", "PASS", "owned settings on disk")
        except (OSError, ValueError, configparser.Error) as error:
            record(f"GTK {version}", "FAIL", str(error))
    try:
        expected = json.loads((source / "zed.json").read_text())
        actual = load_merge_helper().parse_jsonc((config / "zed/settings.json").read_text())
        overrides = actual.get("experimental.theme_overrides", {})
        if actual.get("theme") != expected["theme"] or any(
                overrides.get(k) != v for k, v in expected["experimental.theme_overrides"].items()):
            raise ValueError("owned theme keys differ")
        record("Zed", "PASS", "owned settings on disk")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        record("Zed", "FAIL", str(error))

    try:
        choice = (config / "ghostty/profile-name").read_text().strip()
    except FileNotFoundError:
        choice = "main"
    except OSError as error:
        choice = None
        record("Ghostty profile", "FAIL", str(error))
    if choice == "main":
        file_match("Ghostty Main", source / "ghostty.ghostty", config / "ghostty/profile.ghostty")
    elif choice in ("moss", "slate", "ember", "tide", "dusk", "sand", "frost"):
        record("Ghostty", "OVERRIDE", choice)
    elif choice is not None:
        record("Ghostty", "FAIL", f"unknown profile {choice}")
    file_match("Steam CSS", source / "steam.css", config / "AdwSteamGtk/custom.css")
    record("Steam renderer", "UNVERIFIED", "explicit skin application/restart may be needed")
    firefox = themes.parent / "firefox"
    adoption = firefox / "adoption"
    if adoption.exists():
        try:
            mode = adoption.read_text().strip()
            manifest = json.loads((firefox / "native-host.json").read_text())
            host = pathlib.Path(manifest["path"])
            if (manifest["name"] != "org.helix.firefox_theme"
                    or manifest["allowed_extensions"] != ["firefox-theme@helix.local"]
                    or manifest["type"] != "stdio" or not host.is_absolute()
                    or not host.is_file() or not os.access(host, os.X_OK)
                    or mode not in ("signed", "pending-signing")):
                raise ValueError("invalid native host registration or adoption state")
            record("Firefox native host package", "PASS", "manifest and executable; browser connection not verified")
            if mode == "signed":
                registration = pathlib.Path.home() / ".mozilla/native-messaging-hosts/org.helix.firefox_theme.json"
                if registration.is_symlink() and registration.resolve() == (firefox / "native-host.json").resolve():
                    record("Firefox registration", "PASS", "managed user symlink")
                else:
                    record("Firefox registration", "UNVERIFIED", "restart Firefox; remove preview manifest if present")
            record("Firefox extension", "UNVERIFIED" if mode == "signed" else "PENDING",
                   "signed policy configured; inspect browser" if mode == "signed"
                   else "Mozilla signing required; preview optional")
        except (OSError, ValueError, KeyError, TypeError) as error:
            record("Firefox native host", "FAIL", str(error))
    else:
        record("Firefox", "UNMANAGED", "native adapter not deployed")
    record("Signal", "LIMITED", "system dark preference; internal palette not verified")
    record("hamTunes", "UNMANAGED", "future adapter")
    record("K70 RGB", "UNVERIFIED", "best-effort after publish; inspect keyboard")
    if not live:
        record("Native live appearance", "UNVERIFIED", "no KDE session")
        return rows

    colors = contract["colors"]
    for group, key, role in (
        ("Colors:Window", "BackgroundNormal", "surface"),
        ("Colors:View", "BackgroundNormal", "background"),
        ("Colors:View", "ForegroundNormal", "text"),
        ("Colors:Selection", "BackgroundNormal", "selection"),
        ("Colors:Window", "DecorationFocus", "accent"),
    ):
        value = run("kreadconfig6", "--file", "kdeglobals", "--group", group, "--key", key)
        expected = ",".join(map(str, rgb(colors[role])))
        compare(f"KDE {role}", value, expected)
    scheme = portal_scheme(portal("color-scheme"))
    expected_scheme = kde_portal_scheme(colors["surface"])
    if scheme is None:
        record("XDG color scheme", "UNKNOWN", "portal unavailable or unsupported reply")
    else:
        compare("XDG color scheme", scheme, expected_scheme)
    accent = portal_accent(portal("accent-color"))
    if accent is None:
        record("XDG accent", "UNKNOWN", "portal unavailable or unsupported reply")
    else:
        # KDE publishes QPalette::Highlight, not DecorationFocus.
        expected = rgb(colors["selection"])
        record("XDG accent", "PASS" if all(abs(a-b) <= 1 for a,b in zip(accent, expected))
               else "FAIL", f"expected selection {expected}; observed {accent}")
    record("Qt application rendering", "UNVERIFIED", "physical inspection required")
    return rows


def result(rows):
    if any(status == "FAIL" for _, status, _ in rows):
        return 1
    if any(status == "UNKNOWN" or name == "Native live appearance"
           for name, status, _ in rows):
        return 2
    return 0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", type=pathlib.Path, required=True)
    p.add_argument("--state", type=pathlib.Path, required=True)
    p.add_argument("--themes", type=pathlib.Path, default=pathlib.Path("/etc/helix/themes"))
    p.add_argument("action", choices=("status", "check", "begin", "publish", "copy", "preference"))
    p.add_argument("args", nargs="*")
    a = p.parse_args()
    if a.action == "copy":
        if len(a.args) != 2:
            p.error("copy requires source and destination")
        atomic_text(pathlib.Path(a.args[1]), pathlib.Path(a.args[0]).read_text())
        return 0
    if a.action in ("begin", "publish", "preference"):
        if len(a.args) != 1 or a.args[0] not in IDS:
            p.error("expected a palette ID")
        selected = a.args[0]
        source = a.themes / selected
        contract = read_contract(source, selected)
        if a.action == "preference":
            print("prefer-" + contract["appearance"])
            return 0
        if a.action == "begin":
            atomic_text(a.state / "theme-pending", selected + "\n", 0o600)
            atomic_text(a.state / "theme", selected + "\n", 0o600)
        else:
            atomic_link(a.config / "helix/theme/current", source)
            (a.state / "theme-pending").unlink(missing_ok=True)
        return 0
    if a.args:
        p.error("unexpected arguments")
    live = bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS") and
                "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", ""))
    rows = inspect(a.config, a.state, a.themes, live)
    print("HELIX APPEARANCE AUTHORITY")
    for name, status, detail in rows:
        print(f"{name:29} {status:12} {detail}".rstrip())
    code = result(rows)
    print("Managed appearance checks: " + ("PASS" if code == 0 else "FAIL" if code == 1 else "INCOMPLETE"))
    return code if a.action == "check" else 0


if __name__ == "__main__":
    sys.exit(main())
