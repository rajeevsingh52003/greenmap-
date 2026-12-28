import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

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
                "files": [{"status": "added", "path": "app.py"}],
            }],
            "blocked": [
                {"status": "added", "path": ".env", "reason": "environment file"},
            ],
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


if __name__ == "__main__":
    unittest.main()
