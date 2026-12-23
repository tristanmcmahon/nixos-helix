#!/usr/bin/env python3
"""Audit the Helix CI guest closure before it may become an image.

Usage: audit.py STORE_PATHS_FILE TOPLEVEL [INITRD_CPIO]

INITRD_CPIO is the decompressed initrd: every member of every concatenated
newc archive is checked as if it were a closure file (review M-D).

Fails (exit 1, one line per finding on stderr) when the closure contains:
  - a setuid or setgid file;
  - a file whose name is secret-shaped (private keys, credential stores);
  - private-key material or a GitHub-token-shaped value in any file;
  - an owner or host path (the owner's home, NAS or game mounts, Helix CI
    host state) or a copy of the host configuration;
  - network configuration: networkd/NetworkManager/dhcpcd/wireless/resolver
    files in /etc, a network or ssh daemon unit, or `ip=` on the command line;
  - a kernel module outside the guest's small allow-list (no kvm, netfilter
    or network driver can ever be loaded; review M3 and B1).
Generic NixOS text such as the "/etc/nixos/configuration.nix" hint in fstab
is not an owner path and is not matched. Prints a summary on success.

This is a shape detector: it finds known secret shapes, named owner paths,
setuid bits, network configuration and unexpected kernel modules. It cannot
prove the absence of a secret in an arbitrary encoding; the guarantee that
no credential is in the image comes from nothing configuring one.
Python stdlib only; it reads and never writes.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import sys

SECRET_NAMES = re.compile(
    r"^(secrets?(\.(json|nix|ya?ml|toml|env))?|credentials(\.json)?|\.netrc|\.git-credentials"
    r"|id_(rsa|dsa|ecdsa|ed25519)(_sk)?|app-key\.pem|.*\.(p12|pfx))$"
)
SECRET_CONTENT = re.compile(
    rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----\s*[A-Za-z0-9+/=]{64}"
    rb"|\bgh[pousr]_[A-Za-z0-9]{36}\b"
    rb"|\bgithub_pat_[A-Za-z0-9_]{22,}"
)
OWNER_PATHS = re.compile(
    rb"/home/tristan|/mnt/infernalnexus|/mnt/games|/run/user/1000"
    rb"|/etc/helix-ci/app-key|/var/lib/helix-ci|/etc/hamcomp"
)
HOST_CONFIG_NAMES = {"configuration.nix", "hardware-configuration.nix", "nixpkgs.json"}
NETWORK_ETC = re.compile(
    r"^(systemd/network(/|$)|NetworkManager(/|$)|dhcpcd\.conf$|wpa_supplicant|iwd(/|$)"
    r"|resolv\.conf$|ssh/sshd_config$|systemd/resolved\.conf$)"
)
NETWORK_UNITS = re.compile(
    r"^(network-addresses-|network-link-|dhcpcd|NetworkManager|systemd-networkd|wpa_supplicant"
    r"|iwd|sshd|systemd-resolved|systemd-timesyncd)"
)
# Known self-test keys compiled into libgnutls (public upstream test vectors,
# not credentials), identified by the SHA-256 of their whole PEM block. Any
# other private-key block anywhere in the closure fails the audit.
PUBLISHED_TEST_KEYS = {
    "fed7079dd4491609e4c996e232f366ac434fa4cc9df19df363391d079d470964",
    "5a09eb5df3674472eda0077d83cbccef72692c3d052ab393368ac57295439c58",
    "a4d138d7ef9748464117b44fb9c0a4b5b85a1599a127d02690abaa96d03c16e6",
    "fa0b06a72461ec0a963dcfccb8d5b61bd88a6074fc7271573bff68ab86b8c1af",
    "ef237ea8db4f2ae9ee100e8ced96d29b5dceb0e6a948443e6b8a00b1791f9ec9",
    "f8766749b0c6f9b5661364568226af0ba7ae8d87c0073df24e440de4417521cd",
    "293216817f0d585f0b54f225582f59e7b2e2a795b5f8002e2d71c5e3d49ce9b0",
    "a0b9679665e29ac220dfb0b366317e1b9dd5fe31e9def8b2e511669a041389ae",
    "934b3e9bfd9936c5e30c7f0ed7d36a05e2044f755c0aa433e1d6bef6a68d1391",
    "91ea1699ff6b1a34b4a1d500a9c75a808441e47b9ea68da6fb0195e01ce1dc61",
    "7c4c63ee462e0e700cd9e29c8e0f730b3f1b484c4abdd83f1e69fcd477c061fa",
    "d039c8119a029ab9f9c83c04d67002d887b6bc6026c4264402ab27cdf24cf138",
}


# Every kernel module the guest system or its initrd may carry.
ALLOWED_MODULES = {
    "autofs4", "efivarfs", "erofs", "loop", "overlay", "virtio", "virtio_blk",
    "virtio_console", "virtio_pci", "virtio_pci_legacy_dev", "virtio_pci_modern_dev",
    "virtio_ring",
}  # fmt: skip
MODULE = re.compile(r"^(.+)\.ko(\.(xz|zst|gz))?$")


def _published_test_key(window, start):
    end = window.find(b"PRIVATE KEY-----", window.find(b"-----END ", start))
    if end < 0:
        return False
    block = window[start : end + len(b"PRIVATE KEY-----")]
    return hashlib.sha256(block).hexdigest() in PUBLISHED_TEST_KEYS


def scan_file(path, findings):
    # Whole-file reads keep a PEM block from being split across chunks; the
    # largest file in the guest closure is a few tens of MiB.
    with open(path, "rb") as handle:
        scan_bytes(path, handle.read(), findings)


def scan_bytes(path, data, findings):
    for match in SECRET_CONTENT.finditer(data):
        if match.group(0).startswith(b"-----BEGIN") and _published_test_key(data, match.start()):
            continue
        findings.append(f"secret-shaped content: {path}: {match.group(0)[:40]!r}")
    match = OWNER_PATHS.search(data)
    if match:
        findings.append(f"owner path: {path}: {match.group(0)!r}")


def check_entry(path, findings):
    info = os.lstat(path)
    name = os.path.basename(path)
    if info.st_mode & (stat.S_ISUID | stat.S_ISGID) and not stat.S_ISDIR(info.st_mode):
        findings.append(f"setuid/setgid file: {path}")
    if SECRET_NAMES.match(name):
        findings.append(f"secret-shaped name: {path}")
    if name in HOST_CONFIG_NAMES:
        findings.append(f"host configuration file: {path}")
    module = MODULE.match(name)
    if module and module.group(1) not in ALLOWED_MODULES:
        findings.append(f"kernel module outside the allow-list: {path}")
    if stat.S_ISREG(info.st_mode):
        scan_file(path, findings)


def audit_path(root, findings):
    if os.path.islink(root) or not os.path.isdir(root):
        check_entry(root, findings)
        return
    for directory, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            check_entry(os.path.join(directory, name), findings)


HEX8 = re.compile(rb"[0-9A-Fa-f]{8}")


def cpio_members(data):
    """Yield (name, mode, content) for every member of concatenated newc archives.

    Strict: every header field is 8 hex digits, every member lies wholly
    inside the data, and the offset strictly increases; anything else raises.
    """
    offset = 0
    while offset < len(data):
        if data[offset : offset + 1] == b"\x00":
            offset += 1  # padding between concatenated archives
            continue
        if offset + 110 > len(data):
            raise ValueError(f"truncated cpio header at offset {offset}")
        magic = data[offset : offset + 6]
        if magic not in (b"070701", b"070702"):
            raise ValueError(f"not a newc cpio member at offset {offset}")
        raw = [data[offset + 6 + 8 * i : offset + 14 + 8 * i] for i in range(13)]
        if not all(HEX8.fullmatch(field) for field in raw):
            raise ValueError(f"malformed cpio header field at offset {offset}")
        fields = [int(field, 16) for field in raw]
        mode, size, name_size = fields[1], fields[6], fields[11]
        name_start = offset + 110
        if name_size < 1 or name_start + name_size > len(data):
            raise ValueError(f"cpio name overruns the data at offset {offset}")
        name = data[name_start : name_start + name_size - 1].decode("utf-8", "replace")
        content_start = (name_start + name_size + 3) & ~3
        if content_start + size > len(data):
            raise ValueError(f"truncated cpio member {name!r} at offset {offset}")
        content = data[content_start : content_start + size]
        next_offset = (content_start + size + 3) & ~3
        if next_offset <= offset:
            raise ValueError(f"cpio offset did not advance at {offset}")
        offset = next_offset
        if name != "TRAILER!!!":
            yield name, mode, content


def audit_initrd(cpio_path, findings):
    with open(cpio_path, "rb") as handle:
        data = handle.read()
    count = 0
    for name, mode, content in cpio_members(data):
        count += 1
        label = f"initrd:{name}"
        base = os.path.basename(name)
        if mode & (stat.S_ISUID | stat.S_ISGID) and not stat.S_ISDIR(mode):
            findings.append(f"setuid/setgid file: {label}")
        if SECRET_NAMES.match(base):
            findings.append(f"secret-shaped name: {label}")
        module = MODULE.match(base)
        if module and module.group(1) not in ALLOWED_MODULES:
            findings.append(f"kernel module outside the allow-list: {label}")
        if stat.S_ISREG(mode):
            scan_bytes(label, content, findings)
    if count == 0:
        findings.append("initrd: no members found")
    return count


def audit_network(toplevel, findings):
    etc = os.path.join(toplevel, "etc")
    for directory, dirnames, filenames in os.walk(etc, followlinks=True):
        relative_directory = os.path.relpath(directory, etc)
        for name in dirnames + filenames:
            relative = os.path.normpath(os.path.join(relative_directory, name))
            if NETWORK_ETC.match(relative):
                findings.append(f"network configuration in /etc: {relative}")
            if relative_directory == os.path.join("systemd", "system") and NETWORK_UNITS.match(name):
                if os.path.realpath(os.path.join(directory, name)) != "/dev/null":
                    findings.append(f"network or remote-access unit: {name}")
    with open(os.path.join(toplevel, "kernel-params")) as handle:
        for argument in handle.read().split():
            if argument.startswith(("ip=", "nfsroot=")):
                findings.append(f"network kernel parameter: {argument}")


def main(argv):
    # The guest-root probe variant (ci/probe-guest.nix) also carries msr; the
    # job image passes nothing here.
    extra = os.environ.get("HELIX_CI_AUDIT_EXTRA_MODULES", "").split()
    if any(name not in ("msr",) for name in extra):
        print("helix-ci image audit: only msr may be added to the module allow-list", file=sys.stderr)
        return 1
    ALLOWED_MODULES.update(extra)
    store_paths_file, toplevel = argv[1:3]
    initrd = argv[3] if len(argv) > 3 else None
    with open(store_paths_file) as handle:
        paths = [line.strip() for line in handle if line.strip()]
    findings = []
    for path in paths:
        audit_path(path, findings)
    audit_network(toplevel, findings)
    members = audit_initrd(initrd, findings) if initrd else 0
    if findings:
        for finding in sorted(set(findings)):
            print(f"helix-ci image audit: {finding}", file=sys.stderr)
        return 1
    print(f"helix-ci image audit passed: {len(paths)} store paths, {members} initrd members; no setuid/setgid file,")
    print("secret-shaped name or content, owner path, host configuration or network configuration.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
