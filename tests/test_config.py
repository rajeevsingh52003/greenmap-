import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from commit_agent.cli import main
from commit_agent.config import Config, ConfigError, load
from commit_agent.repo import git


class ConfigTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "commit-agent.json"

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def make_repo(self, name):
        repo = self.root / name
        repo.mkdir()
        git(repo, "init")
        git(repo, "config", "user.email", "me@example.com")
        git(repo, "remote", "add", "origin", "https://example.com/repo.git")
        return repo

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([str(arg) for arg in args])
        return code, out.getvalue(), err.getvalue()

    def test_paths_start_at_the_config_file(self):
        self.write({"repos": ["app"], "email": "me@example.com"})
        self.assertEqual(load(self.path), Config((self.root / "app",), "me@example.com"))

    def test_accepts_a_byte_order_mark(self):
        self.path.write_text('{"repos": []}', encoding="utf-8-sig")
        self.assertEqual(load(self.path), Config())

    def test_rejects_bad_settings(self):
        cases = [[], {"repos": "app"}, {"repos": [1]}, {"email": 5}, {"email": " "}, {"repo": []}]
        for data in cases:
            with self.subTest(data=data):
                self.write(data)
                with self.assertRaises(ConfigError):
                    load(self.path)

    def test_rejects_missing_file_and_broken_json(self):
        with self.assertRaisesRegex(ConfigError, "cannot read"):
            load(self.path)
        self.path.write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, "not valid JSON"):
            load(self.path)

    def test_cli_uses_repos_and_email_from_the_file(self):
        self.make_repo("app")
        self.write({"repos": ["app"], "email": "me@example.com"})
        code, out, _ = self.run_cli("--config", self.path)
        self.assertEqual((code, out), (0, "== app\nNothing to commit.\n"))
        self.write({"repos": ["app"], "email": "other@example.com"})
        code, _, err = self.run_cli("--config", self.path)
        self.assertEqual(code, 1)
        self.assertIn("email does not match", err)

    def test_command_line_wins_over_the_file(self):
        self.make_repo("app")
        other = self.make_repo("other")
        self.write({"repos": ["app"], "email": "wrong@example.com"})
        code, out, _ = self.run_cli(
            other, "--config", self.path, "--email", "me@example.com"
        )
        self.assertEqual((code, out), (0, "== other\nNothing to commit.\n"))

    def test_needs_at_least_one_repo(self):
        with self.assertRaises(SystemExit) as stopped:
            self.run_cli()
        self.assertEqual(stopped.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
