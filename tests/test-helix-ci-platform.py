#!/usr/bin/env python3
"""Offline fixtures for the Helix CI host platform (scripts/helix-ci-platform.py).

No unit is started, nothing is mounted and nothing runs as root: systemctl,
/proc and statvfs are replaced, files live in a temporary directory, and image
sizes are scaled down (GIB is patched) so nothing large is allocated. The
drop-in templates are checked with `systemd-analyze verify` against throwaway
units in a private unit path, so a misspelt directive fails here instead of
being ignored by systemd with a warning.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import time
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("platform", ROOT / "scripts/helix-ci-platform.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

IMAGE = "/mnt/helix_ssd_a/.helix-ci-scratch.img"
MOUNT = "/var/lib/helix-ci"
GOOD_MOUNTINFO = (
    "22 1 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p2 rw\n"
    "97 22 7:1 / /var/lib/helix-ci rw,nosuid,nodev,noexec,noatime shared:50 - ext4 /dev/loop1 rw\n"
)
MEMINFO = "MemTotal:       32769484 kB\nMemAvailable:   22666032 kB\n"
# (template, directory, file name) exactly as services/helix-ci-platform.nix installs them.
DROP_INS = (
    ("platform.conf", "helix-ci-.service.d", "zz-helix-ci-a-platform.conf"),
    ("job.conf", "helix-ci-job@.service.d", "zz-helix-ci-b-job.conf"),
    ("job.conf", "helix-ci-job-.service.d", "zz-helix-ci-b-job.conf"),
    ("admit.conf", "helix-ci-admit@.service.d", "zz-helix-ci-c-admit.conf"),
)
PSI_QUIET = ("some avg10=0.00 avg60=0.00 avg300=0.00 total=1\n"
             "full avg10=0.00 avg60=0.00 avg300=0.00 total=1\n")


def root_lstat(overrides=None):
    """lstat that reports every path as root-owned, mode 0755 directories, except overrides."""
    overrides = overrides or {}

    def lstat(path):
        if path in overrides:
            return overrides[path]
        mode = (stat.S_IFREG | 0o600) if path.endswith(".img") else (stat.S_IFDIR | 0o755)
        return types.SimpleNamespace(st_mode=mode, st_uid=0)
    return lstat


def admit_args(**overrides):
    values = dict(mount=MOUNT, image=IMAGE, arbiter="/bin/false", workers=1, mem_available_mib=12800,
                  psi_memory_full=1.0, psi_cpu_some=40.0, scratch_free_gib=2, root_free_gib=16,
                  cgroup_root="/nonexistent-cgroup-root", job="helix-ci-job:a",
                  settle_sec=0.0, settle_poll=2.0)
    values.update(overrides)
    return argparse.Namespace(**values)


class FakeHost:
    """Host facts for one admission decision; every field can be spoiled."""

    def __init__(self, tmp: Path):
        self.files = {
            "/proc/self/mountinfo": GOOD_MOUNTINFO,
            "/proc/meminfo": MEMINFO,
            "/proc/pressure/memory": PSI_QUIET,
            "/proc/pressure/cpu": PSI_QUIET,
        }
        self.states = {p.COMPILE: "inactive", p.RECOVER: "active"}
        self.jobs = ["helix-ci-job@a.service"]
        self.free = {MOUNT: 15 * p.GIB, "/": 70 * p.GIB}
        self.arbiter_ok = True
        self.backing = {"/dev/loop1": IMAGE}
        self.lstat_overrides = {}
        self.cgroup = tmp / "cgroup"
        self.gaming = tmp / "run" / "gaming"
        self.gaming.parent.mkdir(parents=True)

    def admission(self, **overrides):
        args = admit_args(cgroup_root=str(self.cgroup), **overrides)

        def statvfs(path):
            return types.SimpleNamespace(f_bavail=self.free[path], f_frsize=1)

        def read(path):
            return self.files[str(path)]

        return p.Admission(args, read=read, state=lambda u: self.states.get(u, "inactive"),
                           jobs=lambda: list(self.jobs), statvfs=statvfs,
                           arbiter=lambda: self.arbiter_ok, backing=self.backing.get,
                           lstat=root_lstat(self.lstat_overrides))


class AdmissionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.host = FakeHost(Path(temp.name))
        original = p.ARBITER_ROOT
        p.ARBITER_ROOT = self.host.gaming.parent
        self.addCleanup(setattr, p, "ARBITER_ROOT", original)

    def refused(self, needle, **overrides):
        with self.assertRaises(p.Refused) as caught:
            self.host.admission(**overrides).check(overrides.get("unit", "helix-ci-job@a.service"))
        self.assertIn(needle, str(caught.exception))

    def test_refusal_is_notice_under_journald(self):
        with mock.patch.dict(p.os.environ, {"JOURNAL_STREAM": "8:1"}):
            self.assertEqual(p.refusal_line("x"), "<5>x")
        with mock.patch.dict(p.os.environ, {}, clear=True):
            self.assertEqual(p.refusal_line("x"), "x")

    def test_admits_on_a_quiet_host(self):
        self.host.admission().check("helix-ci-job@a.service")

    def test_gaming_refuses_even_if_the_arbiter_disagreed(self):
        self.host.gaming.touch()
        self.refused("gaming")

    def test_arbiter_must_admit(self):
        self.host.arbiter_ok = False
        self.refused("arbiter not idle")

    def test_hamcomp_compile_excludes_ci(self):
        for state in ("active", "activating", "reloading", "deactivating"):
            self.host.states[p.COMPILE] = state
            self.refused("hamComp compile")
        for state in ("inactive", "failed"):
            self.host.states[p.COMPILE] = state
            self.host.admission().check("helix-ci-job@a.service")

    def test_recovery_must_have_run_this_boot(self):
        for state in ("failed", "inactive", "activating"):
            self.host.states[p.RECOVER] = state
            self.refused("not recovered")

    def test_failed_resume_recovery_refuses(self):
        self.host.states[p.RESUME] = "failed"
        self.refused("after the last resume")
        # Inactive is its normal state between resumes.
        self.host.states[p.RESUME] = "inactive"
        self.host.admission().check("helix-ci-job@a.service")

    def test_image_path_must_be_root_controlled(self):
        cases = {
            "/mnt/helix_ssd_a": (types.SimpleNamespace(st_mode=stat.S_IFDIR | 0o775, st_uid=0), "group- or other-writable"),
            "/mnt": (types.SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=1000), "not owned by root"),
            "/mnt/helix_ssd_a/.helix-ci-scratch.img": (types.SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_uid=0), "not a regular file"),
        }
        for path, (info, needle) in cases.items():
            with self.subTest(path):
                self.host.lstat_overrides.clear()
                self.host.lstat_overrides[path] = info
                self.refused(needle)

    def test_one_worker(self):
        self.host.jobs = ["helix-ci-job@a.service", "helix-ci-job-example-recipe@b.service"]
        self.refused("worker limit 1")
        # The job being admitted never counts against itself, whether as its
        # unit or its own admission unit.
        self.host.jobs = ["helix-ci-job@a.service", "helix-ci-admit@helix-ci-job:a.service"]
        self.host.admission().check("helix-ci-job@a.service")
        self.refused("worker limit", unit="helix-ci-job@c.service")

    def test_a_sibling_template_on_the_same_instance_is_another_worker(self):
        # Review of #260: two templates on one instance must not share a slot.
        self.host.jobs = ["helix-ci-job-probe-x@a.service"]
        self.refused("worker limit 1", unit="helix-ci-job-x@a.service")
        self.host.jobs = ["helix-ci-admit@helix-ci-job-probe-x:a.service"]
        self.refused("worker limit 1", unit="helix-ci-job-x@a.service")

    def test_an_admitted_job_holds_its_slot(self):
        # Admitted (the admit unit active) but the job not yet started: the
        # slot is taken, so a second job is refused.
        self.host.jobs = ["helix-ci-admit@helix-ci-job-x:b.service"]
        self.refused("worker limit 1 reached: helix-ci-admit@helix-ci-job-x:b.service")
        # A job and its own admission unit are one worker, not two.
        self.host.jobs = ["helix-ci-admit@helix-ci-job-x:b.service", "helix-ci-job-x@b.service"]
        self.refused("worker limit 1")
        self.host.admission(workers=2).check("helix-ci-job@a.service")
        # An admission unit whose name does not parse still takes a slot.
        self.host.jobs = ["helix-ci-admit@garbage.service"]
        self.refused("worker limit 1")

    def test_admitted_job_names(self):
        self.assertEqual(p.admitted_job("helix-ci-job-suite-a:0123abcd"), "helix-ci-job-suite-a@0123abcd.service")
        self.assertEqual(p.admitted_job("helix-ci-job:a"), "helix-ci-job@a.service")
        for bad in ("", "a", "helix-ci-job", "helix-ci-job:", ":a", "helix-ci-admit:a", "helix-ci-job-X:a",
                    "helix-ci-job:a:b", "helix-ci-job:../x", "other-job:a"):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    p.admitted_job(bad)

    def test_admit_refuses_a_malformed_job(self):
        for bad in (None, "", "../x", "a b", "-a", "helix-ci-job:a b", "helix-ci-job@a"):
            with self.subTest(bad):
                self.assertEqual(p.admit(admit_args(job=bad)), 1)

    def test_held_slots_counts_jobs_and_admissions(self):
        seen = []

        def units(pattern):
            seen.append(pattern)
            return {p.JOB_PATTERN: ["helix-ci-job@x.service"], p.ADMIT_PATTERN: ["helix-ci-admit@helix-ci-job:y.service"]}[pattern]

        with mock.patch.object(p, "running_units", units):
            self.assertEqual(p.held_slots(), ["helix-ci-job@x.service", "helix-ci-admit@helix-ci-job:y.service"])
        self.assertEqual(sorted(seen), sorted([p.JOB_PATTERN, p.ADMIT_PATTERN]))

    def test_storage_must_be_the_expected_image(self):
        root_only = GOOD_MOUNTINFO.splitlines()[0] + "\n"
        cases = {
            "not mounted": root_only,
            # An automount stub satisfies ConditionPathIsMountPoint; it is not the image.
            "autofs": root_only + "98 22 0:60 / /var/lib/helix-ci rw - autofs systemd-1 rw\n",
            "tmpfs": root_only + "98 22 0:61 / /var/lib/helix-ci rw - tmpfs tmpfs rw\n",
            "read-write": root_only + "98 22 7:1 / /var/lib/helix-ci ro - ext4 /dev/loop1 ro\n",
            "not backed": root_only + "98 22 7:2 / /var/lib/helix-ci rw - ext4 /dev/loop2 rw\n",
        }
        for needle, mountinfo in cases.items():
            with self.subTest(needle):
                self.host.files["/proc/self/mountinfo"] = mountinfo
                self.refused(needle)

    def test_topmost_mount_counts(self):
        # A later mount over the image hides it; the topmost entry decides.
        self.host.files["/proc/self/mountinfo"] = (
            GOOD_MOUNTINFO + "99 97 0:62 / /var/lib/helix-ci rw - tmpfs tmpfs rw\n")
        self.refused("tmpfs")

    def test_disk_headroom(self):
        self.host.free[MOUNT] = 2 * p.GIB - 1
        self.refused("scratch image has under 2 GiB")
        self.host.free[MOUNT] = 2 * p.GIB
        self.host.free["/"] = 16 * p.GIB - 1
        self.refused("root filesystem has under 16 GiB")

    def test_memory_available(self):
        self.host.files["/proc/meminfo"] = "MemAvailable:   13107199 kB\n"
        self.refused("MemAvailable")
        self.host.files["/proc/meminfo"] = "MemAvailable:   13107200 kB\n"
        self.host.admission().check("helix-ci-job@a.service")

    def test_pressure(self):
        self.host.files["/proc/pressure/memory"] = PSI_QUIET.replace(
            "full avg10=0.00", "full avg10=1.00")
        self.refused("memory pressure")
        self.host.files["/proc/pressure/memory"] = PSI_QUIET
        self.host.files["/proc/pressure/cpu"] = PSI_QUIET.replace("some avg10=0.00", "some avg10=40.00")
        self.refused("CPU pressure")

    def test_nix_daemon_above_its_high_mark_defers(self):
        daemon = self.host.cgroup / "system.slice/nix-daemon.service"
        daemon.mkdir(parents=True)
        (daemon / "memory.high").write_text("10737418240\n")
        (daemon / "memory.current").write_text("10737418240\n")
        self.refused("nix-daemon")
        (daemon / "memory.current").write_text("351686656\n")
        self.host.admission().check("helix-ci-job@a.service")
        (daemon / "memory.high").write_text("max\n")
        (daemon / "memory.current").write_text("20000000000\n")
        self.host.admission().check("helix-ci-job@a.service")

    def test_unreadable_state_never_admits(self):
        args = admit_args()
        original = p.Admission

        class Broken(original):
            def check(self, unit=None):
                raise OSError("no /proc")

        p.Admission = Broken
        self.addCleanup(setattr, p, "Admission", original)
        self.assertEqual(p.admit(args), 1)

    def test_only_pressure_refusals_are_transient(self):
        busy = "some avg10=0.00 avg60=0.00 avg300=0.00 total=1\nfull avg10=5.00 avg60=0.00 avg300=0.00 total=1\n"
        self.host.files["/proc/pressure/memory"] = busy
        with self.assertRaises(p.Refused) as caught:
            self.host.admission().check("helix-ci-job@a.service")
        self.assertTrue(caught.exception.transient)
        self.host.files["/proc/pressure/memory"] = PSI_QUIET
        self.host.files["/proc/pressure/cpu"] = "some avg10=90.00 avg60=0.00 avg300=0.00 total=1\n"
        with self.assertRaises(p.Refused) as caught:
            self.host.admission().check("helix-ci-job@a.service")
        self.assertTrue(caught.exception.transient)
        self.host.files["/proc/pressure/cpu"] = PSI_QUIET
        self.host.jobs = ["helix-ci-job@b.service"]
        with self.assertRaises(p.Refused) as caught:
            self.host.admission().check("helix-ci-job@a.service")
        self.assertFalse(caught.exception.transient)
        self.host.jobs = ["helix-ci-job@a.service"]
        self.host.files["/proc/meminfo"] = "MemAvailable:     1024 kB\n"
        with self.assertRaises(p.Refused) as caught:
            self.host.admission().check("helix-ci-job@a.service")
        self.assertIn("MemAvailable", str(caught.exception))
        self.assertFalse(caught.exception.transient)

    def settle(self, outcomes, settle_sec=40.0, check_takes=0.0):
        """Run admit() over a scripted sequence of check outcomes on a fake clock."""
        now = [0.0]
        calls = []

        class Scripted:
            def check(self, unit=None):
                calls.append(unit)
                now[0] += check_takes
                outcome = outcomes[min(len(calls), len(outcomes)) - 1]
                if outcome is not None:
                    raise outcome

        def sleep(seconds):
            now[0] += seconds

        args = admit_args(settle_sec=settle_sec)
        with mock.patch("sys.stderr") as err:
            rc = p.admit(args, admission=Scripted(), clock=lambda: now[0], sleep=sleep)
        text = "".join(c.args[0] for c in err.write.call_args_list)
        return rc, calls, now[0], text

    def test_pressure_is_waited_out(self):
        spike = p.Refused("memory pressure (full avg10) is high", transient=True)
        rc, calls, waited, text = self.settle([spike, spike, spike, None])
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 4)
        self.assertEqual(waited, 6.0)
        self.assertEqual(text.count("admission waiting"), 1, text)
        self.assertNotIn("refused", text)

    def test_pressure_that_persists_is_refused_within_the_bound(self):
        spike = p.Refused("memory pressure (full avg10) is high", transient=True)
        rc, calls, waited, text = self.settle([spike])
        self.assertEqual(rc, 1)
        self.assertLessEqual(waited, 40.0)
        self.assertEqual(len(calls), 21)
        self.assertIn("helix-ci admission refused: memory pressure", text)

    def test_other_refusals_never_wait(self):
        rc, calls, waited, text = self.settle([p.Refused("gaming")])
        self.assertEqual((rc, len(calls), waited), (1, 1, 0.0))
        self.assertNotIn("waiting", text)

    def test_a_lasting_refusal_while_waiting_ends_the_wait(self):
        # Every attempt re-runs the whole check: gaming starting mid-wait refuses.
        spike = p.Refused("CPU pressure (some avg10) is high", transient=True)
        rc, calls, waited, text = self.settle([spike, p.Refused("gaming"), None])
        self.assertEqual((rc, len(calls), waited), (1, 2, 2.0))
        self.assertIn("helix-ci admission refused: gaming", text)

    def test_a_slow_check_is_not_retried_past_the_deadline(self):
        # Each attempt takes 15 s: retrying is only allowed while another
        # attempt (2 s sleep + 15 s) still ends by 40 s.
        spike = p.Refused("memory pressure (full avg10) is high", transient=True)
        rc, calls, ended, text = self.settle([spike], check_takes=15.0)
        self.assertEqual(rc, 1)
        self.assertLessEqual(ended, 40.0)
        self.assertEqual(len(calls), 2)
        self.assertIn("helix-ci admission refused", text)

    def test_no_settle_refuses_at_once(self):
        spike = p.Refused("memory pressure (full avg10) is high", transient=True)
        rc, calls, waited, _ = self.settle([spike, None], settle_sec=0.0)
        self.assertEqual((rc, len(calls), waited), (1, 1, 0.0))

    def test_parsers(self):
        self.assertEqual(p.meminfo_kib(MEMINFO, "MemAvailable"), 22666032)
        self.assertEqual(p.psi_avg10("some avg10=3.50 avg60=0 avg300=0 total=1\n", "some"), 3.5)
        with self.assertRaises(ValueError):
            p.psi_avg10("some avg60=0\n", "some")
        self.assertEqual(p.mount_entry(GOOD_MOUNTINFO, MOUNT), ("ext4", "/dev/loop1", "rw,nosuid,nodev,noexec,noatime"))
        self.assertIsNone(p.loop_backing("/dev/sdb1"))


class SystemctlParsingTest(unittest.TestCase):
    def test_busy_means_running_services_or_queued_job_instances(self):
        outputs = {
            "list-units": ("helix-ci-dispatch.service loaded active running Helix CI dispatch\n"
                           "helix-ci-job@a.service loaded activating start-pre job a\n"),
            "list-jobs": ("12 helix-ci-job@b.service start waiting\n"
                          "13 helix-ci-broker.service start waiting\n"
                          "14 helix-ci-job-example-recipe@c.service start waiting\n"
                          "15 sleep.target start waiting\n"),
        }
        calls = []
        original = p.systemctl
        p.systemctl = lambda *a: (calls.append(a), outputs[a[0]])[1]
        self.addCleanup(setattr, p, "systemctl", original)
        self.assertEqual(p.running_units(p.CI_PATTERN), ["helix-ci-dispatch.service", "helix-ci-job@a.service"])
        self.assertIn("--state=activating,active,deactivating,reloading", calls[-1])
        self.assertEqual(calls[-1][-1], "helix-ci-*.service")
        # A service waiting behind recovery (the broker at boot) is not busy;
        # a queued job instance is (its launcher prepared its scratch).
        self.assertEqual(p.queued_jobs(), ["helix-ci-job@b.service", "helix-ci-job-example-recipe@c.service"])


class CompileGateAndStartTest(unittest.TestCase):
    def test_compile_waits_for_ci(self):
        self.assertEqual(p.compile_gate(None, jobs=lambda: []), 0)
        self.assertEqual(p.compile_gate(None, jobs=lambda: ["helix-ci-job@a.service"]), 1)

        def broken():
            raise OSError("bus")
        self.assertEqual(p.compile_gate(None, jobs=broken), 1)

    def test_start_never_cancels_a_suspend(self):
        calls = []
        args = argparse.Namespace(instance="0f3c-job.1", template="helix-ci-job@")
        self.assertEqual(p.start(args, ctl=lambda *a: calls.append(a)), 0)
        self.assertEqual(calls, [("start", "--job-mode=fail", "--no-block", "helix-ci-job@0f3c-job.1.service")])
        args.template = "helix-ci-job-example-recipe@"
        p.start(args, ctl=lambda *a: calls.append(a))
        self.assertEqual(calls[-1][-1], "helix-ci-job-example-recipe@0f3c-job.1.service")

    def test_start_rejects_odd_names(self):
        for instance in ("", "-x", "../x", "a/b", "a b", "x" * 200):
            with self.subTest(instance):
                with self.assertRaises(ValueError):
                    p.start(argparse.Namespace(instance=instance, template="helix-ci-job@"), ctl=print)
        for template in ("helix-ci-job", "sshd@", "helix-ci-fetch@"):
            with self.assertRaises(ValueError):
                p.start(argparse.Namespace(instance="a", template=template), ctl=print)


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.mount = self.base / "helix-ci"
        self.mount.mkdir()
        self.outside = self.base / "outside"
        self.outside.mkdir()
        (self.outside / "precious").write_text("keep")
        self.calls = []
        self.mountinfo = f"97 22 7:1 / {self.mount} rw - ext4 /dev/loop1 rw\n"

    def recover(self, busy=(), cause="boot", mountinfo=None, now=None, **extra):
        args = argparse.Namespace(mount=str(self.mount), image=IMAGE, cause=cause,
                                  results_days=extra.get("days", 30),
                                  results_max_gib=extra.get("max_gib", 4))
        return p.recover(args, busy=lambda: list(busy), ctl=lambda *a: self.calls.append(a),
                         mountinfo=self.mountinfo if mountinfo is None else mountinfo,
                         backing={"/dev/loop1": IMAGE}.get, now=now or time.time)

    def records(self):
        path = self.mount / "recovery/cancelled.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_unmounted_scratch_is_never_touched(self):
        self.assertEqual(self.recover(mountinfo=""), 1)
        self.assertEqual(list(self.mount.iterdir()), [])

    def test_interrupted_jobs_are_cancelled_and_removed(self):
        self.recover()  # creates the layout
        scratch = self.mount / "scratch"
        (scratch / "job-1").mkdir()
        (scratch / "job-1" / "result.raw").write_bytes(b"x" * 10)
        (scratch / "job-2").mkdir()
        # Planted by a job uid: symlinks out of scratch, at the top and inside.
        (scratch / "job-2" / "escape").symlink_to(self.outside)
        (scratch / "link").symlink_to(self.outside)
        (scratch / "bad name\n").write_text("")
        self.assertEqual(self.recover(cause="resume"), 0)
        self.assertEqual(list(scratch.iterdir()), [])
        self.assertEqual((self.outside / "precious").read_text(), "keep")
        records = self.records()
        self.assertEqual([r["instance"] for r in records], [None, "job-1", "job-2", "link"])
        self.assertTrue(all(r["conclusion"] == "cancelled" and r["cause"] == "resume" for r in records))
        self.assertEqual(bytes.fromhex(records[0]["entry"]), b"bad name\n")
        self.assertIn(("reset-failed", p.JOB_PATTERN), self.calls)

    def test_active_ci_leaves_scratch_to_its_owner(self):
        self.recover()
        (self.mount / "scratch" / "job-9").mkdir()
        self.calls.clear()
        self.assertEqual(self.recover(busy=["helix-ci-dispatch.service"]), 0)
        self.assertTrue((self.mount / "scratch" / "job-9").is_dir())
        self.assertEqual(self.records(), [])
        self.assertNotIn(("reset-failed", p.JOB_PATTERN), self.calls)

    def test_layout_through_a_symlink_is_refused(self):
        (self.mount / "scratch").symlink_to(self.outside)
        with self.assertRaises(OSError):
            self.recover()
        self.assertEqual((self.outside / "precious").read_text(), "keep")

    def test_results_rotate_by_age_then_size(self):
        self.recover()
        results = self.mount / "results" / "repo" / "abc"
        results.mkdir(parents=True)
        now = time.time()
        for index, age_days in enumerate((40, 20, 10, 1)):
            path = results / f"r{index}.json"
            path.write_bytes(b"x" * 400)
            os.utime(path, (now - age_days * 86400,) * 2)
        # A symlinked directory inside results is not followed.
        (self.mount / "results" / "evil").symlink_to(self.outside)
        self.recover(now=lambda: now)
        self.assertEqual(sorted(f.name for f in results.iterdir()), ["r1.json", "r2.json", "r3.json"])
        original = p.GIB
        p.GIB = 1000  # cap 1 "GiB" = 1000 bytes: the oldest go first
        self.addCleanup(setattr, p, "GIB", original)
        self.recover(now=lambda: now, max_gib=1)
        self.assertEqual(sorted(f.name for f in results.iterdir()), ["r2.json", "r3.json"])
        self.assertEqual((self.outside / "precious").read_text(), "keep")

    def test_record_log_is_bounded(self):
        self.recover()
        log = self.mount / "recovery" / "cancelled.jsonl"
        log.write_bytes(b"x" * p.MIB)
        (self.mount / "scratch" / "job-3").mkdir()
        self.recover()
        self.assertEqual(len(log.read_text().splitlines()), 1)
        self.assertEqual((self.mount / "recovery" / "cancelled.jsonl.1").stat().st_size, p.MIB)


class ImageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.host = Path(temp.name)
        original = p.GIB
        p.GIB = 1024  # scale: one "GiB" is 1 KiB, so nothing large is allocated
        self.addCleanup(setattr, p, "GIB", original)
        self.made = []

    def args(self, **overrides):
        values = dict(image=str(self.host / ".helix-ci-scratch.img"), host_mount=str(self.host),
                      size_gib=16, margin_gib=2, pending_image=None, pending_gib=0)
        values.update(overrides)
        return argparse.Namespace(**values)

    def create(self, total_gib, free_gib, mounted=True, lstat=None, **overrides):
        def statvfs(_):
            return types.SimpleNamespace(f_blocks=total_gib * p.GIB, f_bavail=free_gib * p.GIB, f_frsize=1)
        return p.create_image(self.args(**overrides), statvfs=statvfs, ismount=lambda _: mounted,
                              mkfs=lambda fd: self.made.append(os.fstat(fd).st_size),
                              lstat=lstat or root_lstat())

    def test_reserve_matches_hamcomp(self):
        hamcomp = (ROOT / "vendor/hamcomp/hamcomp/storage.py").read_text()
        self.assertIn("return max(50 * GIB, (total_bytes + 9) // 10)", hamcomp)
        p.GIB = 1024 ** 3
        self.assertEqual(p.host_reserve(983_349_346_304), 98_334_934_631)  # helix_ssd_a, 2026-12-23
        self.assertEqual(p.host_reserve(100 * p.GIB), 50 * p.GIB)

    def test_creates_exactly_the_fixed_size_when_hamcomp_keeps_its_reserve(self):
        # helix_ssd_a on 2026-12-23: 916 GiB, 129 GiB free, reserve 92 GiB.
        self.assertEqual(self.create(916, 129), 0)
        image = self.host / ".helix-ci-scratch.img"
        self.assertEqual(image.stat().st_size, 16 * p.GIB)
        self.assertEqual(self.made, [16 * p.GIB])
        self.assertFalse((self.host / ".helix-ci-scratch.img.new").exists())

    def test_blocked_if_hamcomp_would_lose_its_reserve(self):
        # 916 GiB disk: reserve 91.6 + margin 2 = 93.6; 16 + 93.6 = 109.6 needed.
        self.assertEqual(self.create(916, 109), 1)
        self.assertEqual(self.create(916, 110), 0)
        self.assertEqual(self.create(500, 1, mounted=True, image=str(self.host / "small.img")), 1)
        self.assertEqual(sorted(f.name for f in self.host.iterdir()), [".helix-ci-scratch.img"])

    def test_space_owed_to_an_uncreated_hamcomp_image(self):
        pending = self.host / ".hamcomp-workspace.img"
        self.assertEqual(self.create(916, 117, pending_image=str(pending), pending_gib=8), 1)
        pending.write_text("")
        self.assertEqual(self.create(916, 117, pending_image=str(pending), pending_gib=8), 0)

    def test_refused_unless_the_directory_chain_is_root_controlled(self):
        # The real temporary directory is owned by the test user, not root.
        self.assertEqual(self.create(916, 500, lstat=os.lstat), 1)
        self.assertEqual(list(self.host.iterdir()), [])
        writable = types.SimpleNamespace(st_mode=stat.S_IFDIR | 0o777, st_uid=0)
        self.assertEqual(self.create(916, 500, lstat=root_lstat({str(self.host): writable})), 1)
        # A symlinked directory is refused for being a symlink, even root-owned
        # and not writable (isolated from the ownership and mode checks).
        link = types.SimpleNamespace(st_mode=stat.S_IFLNK | 0o755, st_uid=0)
        self.assertEqual(self.create(916, 500, lstat=root_lstat({str(self.host.parent): link})), 1)
        self.assertIn("symlinks are refused", p.root_chain_problem(str(self.host), root_lstat({str(self.host): link})))
        self.assertEqual(list(self.host.iterdir()), [])

    def test_existing_image_under_a_bad_chain_is_refused(self):
        # The chain gates the mount once per boot, not only the first creation.
        image = self.host / ".helix-ci-scratch.img"
        image.write_bytes(b"\0" * (16 * p.GIB))
        writable = types.SimpleNamespace(st_mode=stat.S_IFDIR | 0o777, st_uid=0)
        self.assertEqual(self.create(916, 500, lstat=root_lstat({str(self.host): writable})), 1)
        user = types.SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=1000)
        self.assertEqual(self.create(916, 500, lstat=root_lstat({str(self.host.parent): user})), 1)
        self.assertEqual(self.create(916, 500), 0)
        self.assertEqual(image.stat().st_size, 16 * p.GIB)
        self.assertEqual(self.made, [])

    def test_mkfs_formats_the_open_descriptor(self):
        calls = []
        original = p.subprocess.run
        p.subprocess.run = lambda argv, **kw: calls.append((argv, kw))
        self.addCleanup(setattr, p.subprocess, "run", original)
        p.mkfs_fd(7)
        argv, kw = calls[0]
        self.assertEqual(argv[0], "mkfs.ext4")
        self.assertEqual(argv[-1], "/proc/self/fd/7")
        self.assertEqual(kw["pass_fds"], (7,))
        self.assertTrue(kw["check"])

    def test_never_on_the_root_disk(self):
        self.assertEqual(self.create(916, 500, mounted=False), 1)
        self.assertEqual(list(self.host.iterdir()), [])

    def test_existing_image_is_never_touched(self):
        image = self.host / ".helix-ci-scratch.img"
        image.write_bytes(b"\0" * (16 * p.GIB))
        self.assertEqual(self.create(916, 1), 0)
        self.assertEqual(self.made, [])
        image.write_bytes(b"\0" * (8 * p.GIB))
        self.assertEqual(self.create(916, 500), 1)
        self.assertEqual(image.stat().st_size, 8 * p.GIB)
        image.unlink()
        image.symlink_to(self.host / "elsewhere")
        self.assertEqual(self.create(916, 500), 1)

    def test_failed_format_leaves_nothing(self):
        def boom(_):
            raise subprocess.CalledProcessError(1, "mkfs.ext4")
        with self.assertRaises(subprocess.CalledProcessError):
            p.create_image(self.args(), statvfs=lambda _: types.SimpleNamespace(
                f_blocks=916 * p.GIB, f_bavail=500 * p.GIB, f_frsize=1), ismount=lambda _: True, mkfs=boom,
                lstat=root_lstat())
        self.assertEqual(list(self.host.iterdir()), [])


class DropInTest(unittest.TestCase):
    """The drop-in templates, rendered and checked by systemd itself."""

    def setUp(self):
        self.analyze = shutil.which("systemd-analyze")
        self.assertIsNotNone(self.analyze, "systemd-analyze is required; this check is never skipped")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.units = Path(temp.name) / "units"
        self.units.mkdir()
        self.true = shutil.which("true")
        render = {"@mountPoint@": MOUNT}
        for name, target, file in DROP_INS:
            text = (ROOT / "services/helix-ci-platform" / name).read_text()
            for key, value in render.items():
                text = text.replace(key, value)
            self.assertNotRegex(text, r"@[A-Za-z]+@", "an unrendered placeholder")
            (self.units / target).mkdir(exist_ok=True)
            (self.units / target / file).write_text(text)
        for unit in ("helix-ci-job@.service", "helix-ci-job-example-recipe@.service",
                     "helix-ci-fetch.service", "helix-cistore-recover.service", "helix-ci-admit@.service"):
            (self.units / unit).write_text(f"[Service]\nType=oneshot\nExecStart={self.true}\n")
        for unit in ("helix-ci.slice", "helix-ci-job.slice", "helix-resource-arbiter.service",
                     "helix-cistore-resume.service"):
            (self.units / unit).write_text(
                f"[Service]\nExecStart={self.true}\n" if unit.endswith(".service") else "[Slice]\n")

    def verify(self, unit):
        env = dict(os.environ, SYSTEMD_UNIT_PATH=f"{self.units}:", SYSTEMD_LOG_LEVEL="notice")
        result = subprocess.run([self.analyze, "--user", "--man=no", "verify", unit], env=env,
                                capture_output=True, text=True, timeout=60)
        return result.stdout + result.stderr

    def test_no_directive_is_ignored(self):
        for unit in ("helix-ci-job@x.service", "helix-ci-job-example-recipe@x.service", "helix-ci-fetch.service"):
            with self.subTest(unit):
                output = self.verify(unit)
                self.assertNotRegex(output, r"zz-helix-ci-[a-z-]+\.conf:\d+:", output)

    def test_prefix_drop_ins_reach_every_ci_unit_and_nothing_else(self):
        # A deliberately unknown key in each directory shows which drop-in
        # directories systemd reads for a unit.
        probes = {"helix-ci-.service.d": "ProbeAll", "helix-ci-job@.service.d": "ProbeJob",
                  "helix-ci-job-.service.d": "ProbeRecipe"}
        for target, key in probes.items():
            (self.units / target / f"99-{key}.conf").write_text(f"[Service]\n{key}=1\n")

        def keys(unit):
            output = self.verify(unit)
            return {key for key in probes.values() if f"'{key}'" in output}

        self.assertEqual(keys("helix-ci-job@x.service"), {"ProbeAll", "ProbeJob"})
        self.assertEqual(keys("helix-ci-job-example-recipe@x.service"), {"ProbeAll", "ProbeRecipe"})
        self.assertEqual(keys("helix-ci-fetch.service"), {"ProbeAll"})
        # The admission unit gets the platform's gates but never the job
        # drop-in (which would make it require itself).
        self.assertEqual(keys("helix-ci-admit@x.service"), {"ProbeAll"})
        # Recovery is deliberately outside the prefix: it must run when CI cannot.
        self.assertEqual(keys("helix-cistore-recover.service"), set())

    HOSTILE = ("[Unit]\nConditionPathExists=\nConditionPathIsMountPoint=/elsewhere\n"
               "[Service]\nSlice=other.slice\nTimeoutStopSec=90\nMemoryMax=16G\nMemorySwapMax=8G\n")

    def hostile_launcher(self):
        """A launcher whose unit and own drop-ins (NixOS's overrides.conf too) contradict the platform."""
        job = self.units / "helix-ci-job@.service"
        job.write_text(f"[Service]\nType=oneshot\nExecStart={self.true}\n" + self.HOSTILE.replace("[Service]\n", ""))
        for name in ("50-launcher.conf", "overrides.conf"):
            (self.units / "helix-ci-job@.service.d" / name).write_text(self.HOSTILE)

    def merged(self, unit_files):
        """Final values the way systemd merges them: the unit file, then every
        drop-in in file-name order; the last scalar assignment wins, an empty
        assignment resets a list. The ordering itself is checked against real
        systemd in test_platform_drop_ins_are_applied_last."""
        final = {}
        for path in unit_files:
            for line in path.read_text().splitlines():
                if "=" not in line or line.startswith("#"):
                    continue
                key, _, value = line.partition("=")
                if key.startswith("Condition") or key == "Conflicts":
                    bucket = "Condition" if key.startswith("Condition") else key
                    if value == "":
                        final[bucket] = []
                    else:
                        final.setdefault(bucket, []).append(f"{key}={value}")
                else:
                    final[key] = value
        return final

    def test_platform_settings_survive_a_hostile_launcher(self):
        self.hostile_launcher()
        dirs = ["helix-ci-.service.d", "helix-ci-job@.service.d"]
        dropins = sorted((f for d in dirs for f in (self.units / d).iterdir()), key=lambda f: f.name)
        final = self.merged([self.units / "helix-ci-job@.service"] + dropins)
        # Jobs land in the child slice whose 4608M is the per-job ceiling.
        self.assertEqual(final["Slice"], "helix-ci-job.slice")
        self.assertEqual(final["TimeoutStopSec"], "5")
        self.assertEqual(final["SendSIGKILL"], "yes")
        self.assertEqual(final["MemorySwapMax"], "0")
        # The platform never assigns a unit MemoryMax, so the launcher's own
        # value stands: stricter than 4608M it tightens, looser it is capped
        # by the parent slice (a unit cannot exceed its parent cgroup).
        self.assertEqual(final["MemoryMax"], "16G")
        for _, target, file in DROP_INS:
            self.assertNotIn("\nMemoryMax=", "\n" + (self.units / target / file).read_text())
        # A non-job CI service stays in helix-ci.slice.
        fetch = self.merged([self.units / "helix-ci-fetch.service"]
                            + sorted((self.units / "helix-ci-.service.d").iterdir(), key=lambda f: f.name))
        self.assertEqual(fetch["Slice"], "helix-ci.slice")
        self.assertIn("Conflicts=sleep.target", final["Conflicts"])
        # Conditions accumulate: the launcher's resets come before the platform's
        # file, so they cannot remove its conditions (its own extra condition
        # only adds a restriction).
        self.assertTrue({"ConditionPathExists=!/run/helix-resources/gaming",
                         f"ConditionPathIsMountPoint={MOUNT}"} <= set(final["Condition"]))
        # Real systemd agrees on the merged conditions.
        env = dict(os.environ, SYSTEMD_UNIT_PATH=f"{self.units}:")
        result = subprocess.run([self.analyze, "--user", "condition", "--unit=helix-ci-job@x.service"],
                                env=env, capture_output=True, text=True, timeout=60)
        evaluated = result.stdout + result.stderr
        self.assertIn(f"ConditionPathIsMountPoint={MOUNT}", evaluated)
        self.assertIn("ConditionPathExists=!/run/helix-resources/gaming", evaluated)

    def test_admit_unit_has_no_conditions(self):
        # Review of #260: a skipped admit unit counts as started for the job's
        # Requires=, so it must never be skipped. Real systemd evaluates none
        # of the platform's conditions for it, and still all of them for a job.
        env = dict(os.environ, SYSTEMD_UNIT_PATH=f"{self.units}:")

        def conditions(unit):
            result = subprocess.run([self.analyze, "--user", "condition", f"--unit={unit}"],
                                    env=env, capture_output=True, text=True, timeout=60)
            return result.stdout + result.stderr

        admit = conditions("helix-ci-admit@helix-ci-job:x.service")
        self.assertNotIn("ConditionPath", admit, admit)
        job = conditions("helix-ci-job@x.service")
        self.assertIn(f"ConditionPathIsMountPoint={MOUNT}", job)
        # Control: without the admit drop-in the platform's conditions reach it.
        (self.units / "helix-ci-admit@.service.d" / "zz-helix-ci-c-admit.conf").unlink()
        self.assertIn(f"ConditionPathIsMountPoint={MOUNT}", conditions("helix-ci-admit@helix-ci-job:x.service"))

    def test_platform_drop_ins_are_applied_last(self):
        # Real systemd: Type=oneshot refuses Restart=always on the merged unit.
        # The launcher's drop-ins set it; a probe named like the platform's
        # drop-ins (`zz-helix-ci-`) in the prefix directory sets it back. The
        # unit verifies only if the probe is applied after the launcher's files.
        self.hostile_launcher()
        for name in ("50-launcher.conf", "overrides.conf"):
            with (self.units / "helix-ci-job@.service.d" / name).open("a") as f:
                f.write("Restart=always\n")
        probe = self.units / "helix-ci-.service.d" / "zz-helix-ci-probe.conf"
        probe.write_text("[Service]\nRestart=no\n")
        self.assertNotIn("Restart=", self.verify("helix-ci-job@x.service"))
        # Control: the same probe sorting first loses, so the check is not vacuous.
        probe.rename(probe.with_name("00-helix-ci-probe.conf"))
        self.assertIn("Restart=", self.verify("helix-ci-job@x.service"))

    def test_job_admission_does_not_shadow_the_platform_drop_in(self):
        # systemd merges drop-ins by file name; distinct names keep both, and
        # the job file sorts after the platform's so its Slice= wins.
        names = [file for _, _, file in DROP_INS]
        self.assertLess(names[0], names[1])
        self.assertEqual(len(set(names[0:2])), 2)
        self.assertEqual(len(set(names[::2])), 2)
        nix = (ROOT / "services/helix-ci-platform.nix").read_text()
        for _, target, file in DROP_INS:
            self.assertIn(f'"{target}/{file}"', nix)


if __name__ == "__main__":
    unittest.main()
