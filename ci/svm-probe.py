#!/usr/bin/env python3
"""Helix CI guest-root probe (activation checklist items 2 and 3; review B1, H7, M-C).

Runs as guest root in the probe image variant only (ci/probe-guest.nix), in
place of the supervisor. It never runs candidate code and needs no input.
It writes one line to the marker port:

    HELIX-CI-SVM-PROBE {json}

after `HELIX-CI-BOOT <nonce>`, then deliberately resets the guest so the
host can confirm that a reset ends the VMM (--guest-reset-action exit-vmm)
instead of re-opening the disks. Before the reset it writes a qcow2 header
with a backing file name to the result disk: raw handling means the host
must find those bytes verbatim in a 64 MiB file, and nothing re-opened.

Checks:
- CPUID 0x80000001 ECX bit 2 (SVM) is clear, read with the CPUID
  instruction itself, not /proc/cpuinfo;
- setting EFER.SVME (MSR 0xC0000080 bit 12) through /dev/cpu/0/msr fails:
  the msr driver turns the #GP into EIO;
- after the supervisor's own lock_down: modules_disabled is 1,
  io_uring_disabled is 2 and user namespaces are off;
- the only network interface is lo; block devices are exactly vda, vdb, vdc;
  there is no vsock, kvm or dri device.
"""

import ctypes
import errno
import importlib.util
import json
import mmap
import os
import struct
import sys

EFER = 0xC0000080
SVME = 1 << 12
# push rbx; mov eax, edi; xor ecx, ecx; cpuid; mov eax, ecx; pop rbx; ret
CPUID_ECX = bytes.fromhex("5389f831c90fa289c85bc3")


def cpuid_ecx(leaf):
    region = mmap.mmap(-1, mmap.PAGESIZE, prot=mmap.PROT_READ | mmap.PROT_WRITE | mmap.PROT_EXEC)
    region.write(CPUID_ECX)
    anchor = ctypes.c_char.from_buffer(region)
    function = ctypes.CFUNCTYPE(ctypes.c_uint32, ctypes.c_uint32)(ctypes.addressof(anchor))
    try:
        return function(leaf)
    finally:
        del function, anchor
        region.close()


def efer_probe():
    """(blocked, detail): blocked is True when setting EFER.SVME fails.

    The msr driver is loaded from the probe image's initrd, before lock_down.
    """
    try:
        descriptor = os.open("/dev/cpu/0/msr", os.O_RDWR)
    except OSError as error:
        return False, f"cannot open /dev/cpu/0/msr: {error}"
    try:
        (value,) = struct.unpack("<Q", os.pread(descriptor, 8, EFER))
        if value & SVME:
            return False, f"EFER.SVME is already set ({value:#x})"
        try:
            os.pwrite(descriptor, struct.pack("<Q", value | SVME), EFER)
        except OSError as error:
            return error.errno == errno.EIO, f"wrmsr EFER|SVME raised {errno.errorcode.get(error.errno, error.errno)} (#GP)"
        # It was accepted: restore before reporting the failure.
        os.pwrite(descriptor, struct.pack("<Q", value), EFER)
        return False, "wrmsr EFER|SVME was accepted: SVM is reachable from the guest"
    finally:
        os.close(descriptor)


def read(path):
    try:
        with open(path) as handle:
            return handle.read().strip()
    except OSError as error:
        return f"error: {error}"


def main():
    supervisor_path, result_device, marker_port = sys.argv[1:4]
    spec = importlib.util.spec_from_file_location("supervisor", supervisor_path)
    supervisor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(supervisor)
    marker = supervisor.marker_writer(marker_port)
    with open("/proc/cmdline") as handle:
        _, nonce, _, _ = supervisor.parse_cmdline(handle.read())
    marker(f"HELIX-CI-BOOT {nonce}")
    checks = {}
    ecx = cpuid_ecx(0x80000001)
    checks["cpuid_svm_clear"] = {"ok": not (ecx >> 2) & 1, "detail": f"CPUID 0x80000001 ECX={ecx:#010x}"}
    flags = next((line for line in read("/proc/cpuinfo").splitlines() if line.startswith("flags")), "")
    checks["cpuinfo_no_svm"] = {"ok": " svm" not in f" {flags.split(':', 1)[-1]}", "detail": "svm flag in /proc/cpuinfo"}
    blocked, detail = efer_probe()
    checks["efer_svme_gp"] = {"ok": blocked, "detail": detail}
    supervisor.lock_down({"userNamespaces": False})
    checks["modules_disabled"] = {"ok": read("/proc/sys/kernel/modules_disabled") == "1", "detail": read("/proc/sys/kernel/modules_disabled")}
    checks["io_uring_disabled"] = {"ok": read("/proc/sys/kernel/io_uring_disabled") == "2", "detail": read("/proc/sys/kernel/io_uring_disabled")}
    checks["user_namespaces_off"] = {"ok": read("/proc/sys/user/max_user_namespaces") == "0", "detail": read("/proc/sys/user/max_user_namespaces")}
    interfaces = sorted(os.listdir("/sys/class/net"))
    checks["only_loopback"] = {"ok": interfaces == ["lo"], "detail": " ".join(interfaces)}
    blocks = sorted(name for name in os.listdir("/sys/block") if not name.startswith(("loop", "ram", "zram")))
    checks["disks_vda_vdb_vdc"] = {"ok": blocks == ["vda", "vdb", "vdc"], "detail": " ".join(blocks)}
    devices = sorted(os.listdir("/dev"))
    unwanted = [name for name in devices if name in ("kvm", "vsock", "vhost-net", "vhost-vsock", "dri") or name.startswith("nvidia")]
    checks["no_kvm_vsock_dri"] = {"ok": not unwanted, "detail": " ".join(unwanted)}
    report = {"pass": all(check["ok"] for check in checks.values()), "checks": checks}
    marker("HELIX-CI-SVM-PROBE " + json.dumps(report, sort_keys=True, separators=(",", ":")))
    # H7: a guest-authored qcow2 header with a backing file on the result
    # disk, then a reset. The host must see these bytes raw and the VMM gone.
    header = b"QFI\xfb" + struct.pack(">IQI", 3, 104, 9) + b"\0" * 88 + b"/etc/shadow\0"
    descriptor = os.open(result_device, os.O_WRONLY)
    try:
        os.write(descriptor, header + b"\0" * (4096 - len(header)))
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    marker("HELIX-CI-SVM-PROBE-RESETTING")
    with open("/proc/sysrq-trigger", "w") as handle:
        handle.write("b")
    return 0


if __name__ == "__main__":
    sys.exit(main())
