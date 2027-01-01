import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from commit_agent import checks
from commit_agent.cli import main
from commit_agent.repo import git


class CliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "my-app"
        self.root.mkdir()
        git(self.root, "init")
        git(self.root, "remote", "add", "origin", "https://example.com/repo.git")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(arg) for arg in args])
        return code, out.getvalue(), err.getvalue()

    def test_json_lists_commits_and_blocked_files(self):
        (self.root / "app.py").write_text("print('hi')\n")
        (self.root / ".env").write_text("X=1\n")
        code, out, _ = self.run_cli("--json", self.root)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), [{
            "repo": str(self.root),
            "name": "my-app",
            "commits": [{
                "message": "feat: add app.py",
                "lines_added": 1,
                "lines_removed": 0,
                "files": [{
                    "status": "added",
                    "path": "app.py",
                    "lines_added": 1,
                    "lines_removed": 0,
                }],
            }],
            "blocked": [
                {"status": "added", "path": ".env", "reason": "environment file"},
            ],
            "allowed": [],
            "test_commands": [],
            "test_results": [],
        }])

    def test_json_never_contains_the_secret(self):
        # Joined at runtime so scanners don't flag this file.
        fake = "hunter2" + "hunter2"
        (self.root / "app.py").write_text("pass" + f'word = "{fake}"\n')
        _, out, _ = self.run_cli("--json", self.root)
        self.assertIn("line 1", json.loads(out)[0]["blocked"][0]["reason"])
        self.assertNotIn(fake, out)

    def test_json_stays_valid_when_a_repo_is_skipped(self):
        missing = self.root / "missing"
        code, out, err = self.run_cli("--json", missing, self.root)
        self.assertEqual(code, 1)
        skipped, clean = json.loads(out)
        self.assertEqual(
            skipped, {"repo": str(missing), "error": "folder does not exist"}
        )
        self.assertEqual((clean["commits"], clean["blocked"]), ([], []))
        self.assertIn("Skipped", err)

    def test_text_is_still_the_default(self):
        code, out, _ = self.run_cli(self.root)
        self.assertEqual((code, out), (0, "== my-app\nNothing to commit.\n"))

    def test_shows_line_counts_and_binary_files(self):
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("one\ntwo\n")
        (self.root / "src" / "logo.png").write_bytes(b"\x89PNG\0")
        _, out, _ = self.run_cli(self.root)
        self.assertIn("1. feat: add 2 files in src (+2 -0, 1 binary)\n", out)
        _, out, _ = self.run_cli("--json", self.root)
        logo = json.loads(out)[0]["commits"][0]["files"][1]
        self.assertEqual((logo["path"], logo["lines_added"]), ("src/logo.png", None))

    def test_shows_the_test_command(self):
        (self.root / "test_app.py").write_text("import unittest\n")
        _, out, _ = self.run_cli(self.root)
        self.assertTrue(out.endswith("\nTest command: python -m unittest\n"))
        _, out, _ = self.run_cli("--json", self.root)
        self.assertEqual(
            json.loads(out)[0]["test_commands"], ["python -m unittest"]
        )

    def test_runs_the_tests_only_when_asked(self):
        (self.root / "test_app.py").write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_it(self):\n"
            "        open('ran.txt', 'w').close()\n"
        )
        code, out, _ = self.run_cli(self.root)
        self.assertEqual(code, 0)
        self.assertFalse((self.root / "ran.txt").exists())
        code, out, err = self.run_cli("--test", self.root)
        self.assertEqual(code, 0)
        self.assertTrue((self.root / "ran.txt").exists())
        self.assertRegex(
            out, r"\nTest command: python -m unittest \(passed, \d+\.\ds\)\n$"
        )
        self.assertNotIn("ran.txt", out)  # the plan is made before the tests run
        self.assertIn("Running python -m unittest in my-app", err)

    def test_failing_tests_are_reported_and_set_the_exit_code(self):
        (self.root / "test_app.py").write_text("raise ValueError\n")
        code, out, _ = self.run_cli("--json", "--test", self.root)
        self.assertEqual(code, 1)
        report = json.loads(out)[0]
        self.assertEqual(report["commits"][0]["message"], "test: add test_app.py")
        result = report["test_results"][0]
        self.assertEqual(
            (result["command"], result["status"], result["exit_code"]),
            ("python -m unittest", "failed", 1),
        )

    def test_ignored_warning_is_planned_but_still_shown(self):
        (self.root / ".commitagentignore").write_text("fake.pem\n")
        (self.root / "fake.pem").write_text("not a key\n")
        (self.root / "real.pem").write_text("not listed\n")
        _, out, _ = self.run_cli("--json", self.root)
        report = json.loads(out)[0]
        planned = [f["path"] for c in report["commits"] for f in c["files"]]
        self.assertIn("fake.pem", planned)
        self.assertNotIn("real.pem", planned)
        self.assertEqual([f["path"] for f in report["allowed"]], ["fake.pem"])
        self.assertEqual([f["path"] for f in report["blocked"]], ["real.pem"])
        _, out, _ = self.run_cli(self.root)
        self.assertIn(
            "Allowed by .commitagentignore:\n     fake.pem (credentials file)", out
        )

    def test_large_files_cannot_be_ignored(self):
        (self.root / ".commitagentignore").write_text("fake.pem\n")
        (self.root / "fake.pem").write_text("x" * 50)
        with patch.object(checks, "MAX_BYTES", 40):
            _, out, _ = self.run_cli("--json", self.root)
        report = json.loads(out)[0]
        self.assertEqual(report["allowed"], [])
        self.assertEqual(report["blocked"][0]["reason"], checks.TOO_LARGE)

    def test_blocks_a_secret_that_is_only_in_the_staged_version(self):
        # Joined at runtime so scanners don't flag this file.
        fake = "hunter2" + "hunter2"
        for name in ("edited.py", "deleted.py"):
            (self.root / name).write_text("pass" + f'word = "{fake}"\n')
        git(self.root, "add", ".")
        (self.root / "edited.py").write_text("print('clean now')\n")
        (self.root / "deleted.py").unlink()
        _, out, _ = self.run_cli("--json", self.root)
        report = json.loads(out)[0]
        self.assertEqual(report["commits"], [])
        reason = "possible hard-coded secret on line 1 of the staged version"
        self.assertEqual(
            {f["path"]: f["reason"] for f in report["blocked"]},
            {"edited.py": reason, "deleted.py": reason},
        )
        self.assertNotIn(fake, out)

    def test_large_staged_version_cannot_be_ignored(self):
        (self.root / ".commitagentignore").write_text("fake.pem\n")
        (self.root / "fake.pem").write_text("x" * 50)
        git(self.root, "add", "fake.pem")
        (self.root / "fake.pem").write_text("small")
        with patch.object(checks, "MAX_BYTES", 40):
            _, out, _ = self.run_cli("--json", self.root)
        report = json.loads(out)[0]
        self.assertEqual(report["allowed"], [])
        self.assertEqual(report["blocked"][0]["reason"], checks.STAGED_TOO_LARGE)


if __name__ == "__main__":
    unittest.main()
