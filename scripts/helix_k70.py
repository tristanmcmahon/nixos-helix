"""Apply the published Helix palette to one ckb-next Corsair K70 RGB."""
import json
import os
from pathlib import Path
import re
import stat
import sys


def command(contract):
    if contract.get("schemaVersion") != 1:
        raise ValueError("unsupported palette version")
    colors = contract["colors"]
    base, bright = colors["accent"], colors["accentBright"]
    if not all(re.fullmatch(r"#[0-9a-fA-F]{6}", value) for value in (base, bright)):
        raise ValueError("invalid RGB value")
    return f"active rgb {base[1:]} esc,up,down,left,right:{bright[1:]}\n".encode()


def keyboard(root):
    matches = []
    for device in root.glob("ckb[1-9]*"):
        if device.is_symlink() or not device.name[3:].isdigit():
            continue
        try:
            features = (device / "features").read_text().lower().split()
        except FileNotFoundError:
            continue
        if features[:2] == ["corsair", "k70"] and "rgb" in features[2:]:
            matches.append(device / "cmd")
    if len(matches) != 1:
        raise ValueError(f"found {len(matches)} matching K70 RGB devices")
    return matches[0]


def send(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        if not stat.S_ISFIFO(os.fstat(fd).st_mode):
            raise ValueError("expected ckb-next command FIFO")
        if os.write(fd, data) != len(data):
            raise OSError("incomplete lighting command")
    finally:
        os.close(fd)


def main():
    if sys.argv[1:] not in ([], ["--idle"], ["--dry-run"]):
        raise ValueError("usage: helix-k70 [--dry-run|--idle]")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if "--idle" in sys.argv:
        data = b"idle\n"
    else:
        data = command(json.loads((config / "helix/theme/current/palette.json").read_text()))
    path = keyboard(Path("/dev/input"))
    if "--dry-run" in sys.argv:
        print(path, data.decode().strip())
        return
    if any(p == b"ckb-next" for p in processes()):
        raise ValueError("ckb-next GUI running")
    send(path, data)
    print("K70 RGB command sent to", path)


def processes():
    for path in Path("/proc").glob("[0-9]*/comm"):
        try:
            yield path.read_bytes().strip()
        except OSError:
            continue


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        sys.exit(f"K70 RGB skipped: {error}")
