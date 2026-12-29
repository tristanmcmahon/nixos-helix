#!/usr/bin/env python3
"""Effective /dev/kvm and vhost permissions in a built Helix configuration.

Usage: check-kvm-device-policy.py UDEV_RULES_DIR TMPFILES_DIR SYSTEMD_TMPFILES

Evaluation-time invariants (tests/invariants/virtualisation.nix) see only
this repository's own rules. This check reads the generated rule
directories, including every udev and tmpfiles package, and replays them in
the order systemd does:

- udev: files sorted by name, rules in order; a later MODE= or GROUP=
  overrides an earlier one, and := makes a value final. A rule counts when
  it could match the device: its KERNEL glob matches the node name (or it
  has none) and its SUBSYSTEM, if any, could be misc. Other conditions are
  assumed to match, so the check errs towards reporting.
- tmpfiles: not replayed by hand. The real systemd-tmpfiles runs over the
  relevant lines in a scratch root (see tmpfiles_effective); `z` lines, for
  example, are adjustments that all apply in file order.

The effective result must be 0660 root:kvm for all three nodes, and /dev/kvm
must carry the group:nixbld:rw ACL from both udev and tmpfiles.
"""
import fnmatch
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

DEVICES = ("kvm", "vhost-net", "vhost-vsock")
TOKEN = re.compile(r'([A-Z_]+)(\{[^}]*\})?\s*(==|!=|\+=|-=|:=|=)\s*"((?:[^"\\]|\\.)*)"')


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


def tmpfiles_effective(directory, systemd_tmpfiles):
    """Run the real systemd-tmpfiles over the generated tmpfiles.d.

    Every line that can touch a node (its path, a glob matching it, or a
    recursive Z on a parent) is copied, in its own file and order, into a
    scratch root whose nodes start out 0666 (the kernel's and udev's
    default). User and group are replaced by "-" so the run needs no
    privilege, and ACL lines are set aside (checked separately). Then
    `systemd-tmpfiles --root=R --create` applies them, exactly as at boot,
    and the resulting modes are read back. Groups and ACLs are checked from
    the same lines: every group any line sets must be kvm.
    """
    root = tempfile.mkdtemp(prefix="kvm-tmpfiles-")
    try:
        os.makedirs(os.path.join(root, "etc", "tmpfiles.d"))
        os.makedirs(os.path.join(root, "dev"))
        for device in DEVICES:
            node = os.path.join(root, "dev", device)
            with open(node, "w"):
                pass
            os.chmod(node, 0o666)
        groups, acl = [], False
        for name in sorted(os.listdir(directory)):
            if not name.endswith(".conf"):
                continue
            kept = []
            with open(os.path.join(directory, name), errors="replace") as handle:
                for line in handle:
                    fields = line.split()
                    if len(fields) < 2 or fields[0].startswith("#"):
                        continue
                    kind, path = fields[0], fields[1]
                    touched = [
                        device for device in DEVICES
                        if fnmatch.fnmatchcase(f"/dev/{device}", path)
                        or (kind.startswith("Z") and f"/dev/{device}".startswith(path.rstrip("/") + "/"))
                    ]
                    if not touched:
                        continue
                    if kind.rstrip("+!-=~^$?").upper() == "A":
                        if "/dev/kvm" in [f"/dev/{d}" for d in touched] and "group:nixbld:rw" in line:
                            acl = True
                        continue
                    if len(fields) > 4 and fields[4] != "-":
                        groups.append((name, fields[4]))
                    fields = fields + ["-"] * (5 - len(fields))
                    fields[3] = fields[4] = "-"
                    kept.append(" ".join(fields))
            if kept:
                with open(os.path.join(root, "etc", "tmpfiles.d", name), "w") as handle:
                    handle.write("\n".join(kept) + "\n")
        run = subprocess.run(
            [systemd_tmpfiles, f"--root={root}", "--create"] + [f"--prefix=/dev/{device}" for device in DEVICES],
            capture_output=True, text=True, timeout=60, check=False,
        )
        modes = {device: stat.S_IMODE(os.lstat(os.path.join(root, "dev", device)).st_mode) for device in DEVICES}
        return modes, groups, acl, run
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main():
    udev_dir, tmpfiles_dir, systemd_tmpfiles = sys.argv[1:4]
    problems = []
    modes, groups, tmpfiles_acl, run = tmpfiles_effective(tmpfiles_dir, systemd_tmpfiles)
    if run.returncode != 0:
        problems.append(f"systemd-tmpfiles failed ({run.returncode}): {run.stderr.strip()[-500:]}")
    for device in DEVICES:
        udev_modes, udev_groups, udev_acl = udev_effective(udev_dir, device)
        if udev_modes != {"0660"} or udev_groups != {"kvm"}:
            problems.append(f"udev may leave /dev/{device} at MODE in {sorted(map(str, udev_modes))}, GROUP in {sorted(map(str, udev_groups))}")
        if modes[device] != 0o660:
            problems.append(f"systemd-tmpfiles leaves /dev/{device} at {modes[device]:04o}")
        if device == "kvm" and not (udev_acl and tmpfiles_acl):
            problems.append(f"/dev/kvm lacks the nixbld ACL (udev={udev_acl}, tmpfiles={tmpfiles_acl})")
    for name, group in groups:
        if group != "kvm":
            problems.append(f"tmpfiles {name} sets a KVM or vhost node's group to {group}")
    for problem in problems:
        print(f"kvm device policy: {problem}", file=sys.stderr)
    if problems:
        return 1
    print("kvm device policy: /dev/kvm, /dev/vhost-net and /dev/vhost-vsock are 0660 root:kvm "
          "(udev replayed, systemd-tmpfiles run); /dev/kvm has group:nixbld:rw")
    return 0


if __name__ == "__main__":
    sys.exit(main())
