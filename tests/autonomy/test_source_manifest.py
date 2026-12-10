import base64
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from source_manifest import collect


class SourceManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name) / "work"
        self.bare = Path(self.tmp.name) / "objects.git"
        self.work.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.write("README.md", "baseline")
        self.write("scripts/check.sh", "original")
        self.base = self.commit()
        self.git("clone", "-q", "--bare", str(self.work), str(self.bare))

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.work).decode().strip()

    def write(self, path, content):
        p = self.work / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def observe(self):
        head = self.commit()
        self.git("push", "-q", str(self.bare), "HEAD:refs/heads/candidate")
        result = collect(self.bare, self.base, head)
        self.assertEqual(result, collect(self.bare, self.base, head))
        self.assertEqual(result["observation"]["qualification"], "UNQUALIFIED")
        return result["observation"]

    def test_docs_only_never_qualifies(self):
        self.write("README.md", "updated")
        self.assertEqual(self.observe()["source_decision"], "PROVISIONAL")

    def test_protected_script(self):
        self.write("scripts/check.sh", "changed")
        self.assertEqual(self.observe()["changes"][0]["source_class"], "DENY_PROTECTED_PATH")

    def test_new_nix_module(self):
        self.write("unexpected.nix", "{}")
        self.assertEqual(self.observe()["source_decision"], "DENY")

    def test_rename_preserves_both_paths(self):
        (self.work / "docs").mkdir()
        self.git("mv", "scripts/check.sh", "docs/innocent.md")
        changes = self.observe()["changes"]
        self.assertEqual({c["operation"] for c in changes}, {"add", "delete"})
        self.assertIn("DENY_PROTECTED_PATH", {c["source_class"] for c in changes})

    def test_symlink(self):
        (self.work / "README.md").unlink()
        (self.work / "README.md").symlink_to("/etc/passwd")
        self.assertEqual(self.observe()["source_decision"], "DENY")

    def test_executable_mode(self):
        os.chmod(self.work / "README.md", 0o755)
        self.assertEqual(self.observe()["source_decision"], "DENY")

    def test_newline_filename(self):
        self.write("docs/a\nb.md", "bad path")
        change = self.observe()["changes"][0]
        self.assertEqual(base64.b64decode(change["path_b64"]), b"docs/a\nb.md")
        self.assertEqual(change["source_class"], "DENY_NONREGULAR_OR_PATH")

    def test_moving_ref_not_input(self):
        self.write("README.md", "updated")
        self.observe()
        with self.assertRaises(ValueError):
            collect(self.bare, self.base, "refs/heads/candidate")

    def test_gitlink(self):
        self.git("update-index", "--add", "--cacheinfo", "160000," + self.base + ",vendor/sub")
        # Commit staged gitlink without git add -A deleting absent directory.
        self.git("commit", "-qm", "gitlink")
        head = self.git("rev-parse", "HEAD")
        self.git("push", "-q", str(self.bare), "HEAD:refs/heads/candidate")
        self.assertEqual(collect(self.bare, self.base, head)["observation"]["source_decision"], "DENY")

    def test_nonbare_refused(self):
        with self.assertRaises(ValueError):
            collect(self.work / ".git", self.base, self.base)

    def test_noop_denied(self):
        self.assertEqual(collect(self.bare, self.base, self.base)["observation"]["source_decision"], "DENY")

    def test_missing_object(self):
        with self.assertRaises(subprocess.CalledProcessError):
            collect(self.bare, self.base, "0" * 40)

    def test_replacement_ref_ignored(self):
        self.write("README.md", "updated")
        head = self.commit()
        self.git("push", "-q", str(self.bare), "HEAD:refs/heads/candidate")
        self.git("--git-dir=" + str(self.bare), "replace", head, self.base)
        self.assertEqual(collect(self.bare, self.base, head)["observation"]["source_decision"], "PROVISIONAL")
