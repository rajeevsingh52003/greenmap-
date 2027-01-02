import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from commit_agent.cli import inspect, main
from commit_agent.committer import make_commit
from commit_agent.repo import RepoError, git


class CommitterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "my-app"
        self.root.mkdir()
        git(self.root, "init")
        git(self.root, "remote", "add", "origin", "https://example.com/repo.git")
        for key, value in {
            "user.name": "Me", "user.email": "me@example.com",
            "commit.gpgsign": "false", "core.autocrlf": "false",
        }.items():
            git(self.root, "config", key, value)

    def write(self, **files):
        for name, text in files.items():
            (self.root / f"{name}.py").write_text(text)

    def first_commit(self, **files):
        self.write(**files)
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "start")

    def commit_all(self):
        for commit in inspect(self.root).commits:
            make_commit(self.root, commit)

    def status(self):
        return git(self.root, "status", "--porcelain").splitlines()

    def last_commit(self):
        return git(
            self.root, "show", "--root", "--no-renames", "--format=", "--name-status"
        ).split()

    def run_commit(self, *answers):
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err),
            patch("builtins.input", side_effect=[*answers, EOFError]),
        ):
            code = main(["commit", str(self.root)])
        return code, out.getvalue(), err.getvalue()

    def test_commits_only_after_a_yes(self):
        self.write(app="x = 1\n")
        (self.root / "README.md").write_text("hello\n")
        code, out, _ = self.run_commit("maybe", "n", "y")
        self.assertEqual(code, 0)
        self.assertIn("Type y for yes", out)
        self.assertIn("Skipped.", out)
        self.assertEqual(git(self.root, "log", "--format=%s"), "feat: add app.py\n")
        self.assertEqual(self.status(), ["?? README.md"])

    def test_no_answer_makes_no_commit(self):
        self.write(app="x = 1\n")
        for answers in ([], ["q"], [""]):
            code, out, _ = self.run_commit(*answers)
            self.assertEqual(code, 0)
            self.assertNotIn("Committed", out)
        self.assertEqual(self.status(), ["?? app.py"])

    def test_commits_changes_deletions_and_renames(self):
        self.first_commit(edit="x = 1\n", gone="y = 1\n", before="z = 1\nz = 2\n")
        self.write(edit="x = 2\n")
        (self.root / "gone.py").unlink()
        git(self.root, "mv", "before.py", "after.py")
        self.commit_all()
        self.assertEqual(self.status(), [])
        self.assertEqual(
            self.last_commit(),
            ["A", "after.py", "D", "before.py", "M", "edit.py", "D", "gone.py"],
        )

    def test_other_staged_files_stay_staged(self):
        self.first_commit(app="x = 1\n")
        self.write(app="x = 2\n")
        (self.root / ".env").write_text("X=1\n")
        git(self.root, "add", "-f", ".env")
        self.commit_all()
        self.assertEqual(self.last_commit(), ["M", "app.py"])
        self.assertEqual(self.status(), ["A  .env"])

    def test_untracking_a_file_does_not_commit_its_disk_version(self):
        (self.root / ".env").write_text("X=1\n")
        self.first_commit(app="x = 1\n")
        git(self.root, "rm", "--cached", ".env")
        (self.root / ".env").write_text("X=new\n")
        self.commit_all()
        self.assertEqual(self.last_commit(), ["D", ".env"])
        self.assertTrue((self.root / ".env").exists())

    def test_file_names_are_not_patterns(self):
        (self.root / "[ab].py").write_text("x = 1\n")
        commit = inspect(self.root).commits[0]
        self.write(a="y = 1\n")
        make_commit(self.root, commit)
        self.assertEqual(self.last_commit(), ["A", "[ab].py"])
        self.assertEqual(self.status(), ["?? a.py"])

    def test_keeps_the_executable_setting(self):
        self.write(run="x = 1\n")
        # Windows never reads this setting from disk. Act the same way everywhere.
        git(self.root, "config", "core.filemode", "false")
        git(self.root, "add", "--chmod=+x", "run.py")
        self.commit_all()
        self.assertTrue(git(self.root, "ls-tree", "HEAD").startswith("100755"))

    def test_stops_if_a_secret_appears_after_the_preview(self):
        self.first_commit(app="x = 1\n")
        self.write(app="x = 2\n")
        commit = inspect(self.root).commits[0]
        # Joined at runtime so scanners don't flag this file.
        fake = "hunter2" + "hunter2"
        self.write(app="pass" + f'word = "{fake}"\n')
        with self.assertRaisesRegex(RepoError, "not safe any more") as caught:
            make_commit(self.root, commit)
        self.assertNotIn(fake, str(caught.exception))
        self.assertEqual(git(self.root, "log", "--format=%s"), "start\n")
        self.assertEqual(self.status(), [" M app.py"])

    def test_a_refused_commit_changes_nothing(self):
        self.write(app="x = 1\n")
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'hook says no' >&2\nexit 1\n", newline="\n")
        hook.chmod(0o755)
        git(self.root, "config", "core.hooksPath", str(hook.parent))
        code, _, err = self.run_commit("y")
        self.assertEqual(code, 1)
        self.assertIn("hook says no", err)
        self.assertEqual(self.status(), ["?? app.py"])

    def test_refuses_during_a_merge(self):
        self.first_commit(app="x = 1\n")
        head = git(self.root, "rev-parse", "HEAD")
        (self.root / ".git" / "MERGE_HEAD").write_text(head)
        self.write(app="x = 2\n")
        with self.assertRaisesRegex(RepoError, "merge"):
            self.commit_all()

    def test_a_repo_inside_the_repo_is_blocked(self):
        inner = self.root / "inner"
        inner.mkdir()
        git(inner, "init")
        (inner / "a.py").write_text("x = 1\n")
        git(inner, "add", ".")
        git(
            inner, "-c", "user.name=Me", "-c", "user.email=me@example.com",
            "-c", "commit.gpgsign=false", "commit", "-m", "inner",
        )
        report = inspect(self.root)
        self.assertEqual(report.commits, [])
        self.assertEqual(report.blocked[0][1], "separate git repo")


if __name__ == "__main__":
    unittest.main()
