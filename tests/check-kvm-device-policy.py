#!/usr/bin/env python3
"""Effective /dev/kvm and vhost permissions in a built Helix configuration.

Usage: check-kvm-device-policy.py UDEV_RULES_DIR TMPFILES_DIR

Evaluation-time invariants (tests/invariants/virtualisation.nix) see only
this repository's own rules. This check reads the generated rule
directories, including every udev and tmpfiles package, and replays them in
the order systemd does:

- udev: files sorted by name, rules in order; a later MODE= or GROUP=
  overrides an earlier one, and := makes a value final. A rule counts when
  it could match the device: its KERNEL glob matches the node name (or it
  has none) and its SUBSYSTEM, if any, could be misc. Other conditions are
  assumed to match, so the check errs towards reporting.
- tmpfiles: for one path, the first file by name to set its mode wins.

The effective result must be 0660 root:kvm for all three nodes, and /dev/kvm
must carry the group:nixbld:rw ACL from both udev and tmpfiles.
"""
import fnmatch
import os
import re
import sys

DEVICES = ("kvm", "vhost-net", "vhost-vsock")
TOKEN = re.compile(r'([A-Z_]+)(\{[^}]*\})?\s*(==|!=|\+=|-=|:=|=)\s*"((?:[^"\\]|\\.)*)"')
MODE_TYPES = {"z", "Z", "c", "c+", "c!", "c+!", "b", "b+", "b!"}


def udev_lines(directory):
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".rules"):
            continue
        with open(os.path.join(directory, name), errors="replace") as handle:
            pending = ""
            for raw in handle:
                line = pending + raw.rstrip("\n")
                if line.endswith("\\"):
                    pending = line[:-1]
                    continue
                pending = ""
                if line.strip() and not line.lstrip().startswith("#"):
                    yield name, line


def glob_matches(pattern, value):
    return any(fnmatch.fnmatchcase(value, alternative) for alternative in pattern.split("|"))


def udev_effective(directory, device):
    """The set of MODE and GROUP values the device may end with.

    A rule whose conditions are all known (KERNEL, NAME, DEVNAME, SUBSYSTEM,
    ACTION) and match replaces the value; a rule with any other condition
    might or might not apply, so it adds its value as a possibility.
    """
    modes, groups = {None}, {None}
    final_mode = final_group = False
    acl = False
    for name, line in udev_lines(directory):
        tokens = TOKEN.findall(line)
        could_match, certain = True, True
        for key, _, op, value in tokens:
            if op not in ("==", "!="):
                continue
            if key in ("KERNEL", "NAME"):
                hit = glob_matches(value, device)
            elif key == "DEVNAME":
                hit = glob_matches(value, f"/dev/{device}")
            elif key == "SUBSYSTEM":
                hit = glob_matches(value, "misc")
            elif key == "ACTION":
                hit = glob_matches(value, "add") or glob_matches(value, "change")
            else:
                certain = False
                continue
            if (op == "==" and not hit) or (op == "!=" and hit):
                could_match = False
        if not could_match:
            continue
        for key, _, op, value in tokens:
            if key == "MODE" and op in ("=", ":=") and not final_mode:
                modes = {value} if certain else modes | {value}
                final_mode = certain and op == ":="
            elif key == "GROUP" and op in ("=", ":=") and not final_group:
                groups = {value} if certain else groups | {value}
                final_group = certain and op == ":="
            elif key == "RUN" and device == "kvm" and certain and "setfacl -m group:nixbld:rw /dev/kvm" in value:
                acl = True
    return modes, groups, acl


def tmpfiles_effective(directory, device):
    path = f"/dev/{device}"
    winner, acl = None, False
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".conf"):
            continue
        with open(os.path.join(directory, name), errors="replace") as handle:
            for line in handle:
                fields = line.split()
                if len(fields) < 2 or fields[0].startswith("#") or fields[1] != path:
                    continue
                kind = fields[0].rstrip("-=~^$?")
                if kind in MODE_TYPES and winner is None and len(fields) >= 3 and fields[2] != "-":
                    winner = (name, fields[2], fields[4] if len(fields) > 4 else "-")
                if kind in ("a", "a+") and "group:nixbld:rw" in line:
                    acl = True
        # The first file that names the path settles it.
    return winner, acl


def main():
    udev_dir, tmpfiles_dir = sys.argv[1:3]
    problems = []
    for device in DEVICES:
        modes, groups, udev_acl = udev_effective(udev_dir, device)
        if modes != {"0660"} or groups != {"kvm"}:
            problems.append(f"udev may leave /dev/{device} at MODE in {sorted(map(str, modes))}, GROUP in {sorted(map(str, groups))}")
        winner, tmpfiles_acl = tmpfiles_effective(tmpfiles_dir, device)
        if winner is None or winner[1:] != ("0660", "kvm"):
            problems.append(f"tmpfiles leaves /dev/{device} at {winner}")
        if device == "kvm" and not (udev_acl and tmpfiles_acl):
            problems.append(f"/dev/kvm lacks the nixbld ACL (udev={udev_acl}, tmpfiles={tmpfiles_acl})")
    for problem in problems:
        print(f"kvm device policy: {problem}", file=sys.stderr)
    if problems:
        return 1
    print("kvm device policy: /dev/kvm, /dev/vhost-net and /dev/vhost-vsock are 0660 root:kvm; /dev/kvm has group:nixbld:rw")
    return 0


if __name__ == "__main__":
    sys.exit(main())
