import tempfile
import unittest
from pathlib import Path

from commit_agent.cli import as_text, inspect
from commit_agent.repo import (
    Change, RepoError, git, parse_status, staged_contents, validate,
)


class ParseStatusTests(unittest.TestCase):
    def test_reads_each_kind_of_change(self):
        output = "?? new file.py\0 M app.py\0 D old.py\0R  after.py\0before.py\0"
        self.assertEqual(parse_status(output), [
            Change("added", "new file.py"),
            Change("modified", "app.py"),
            Change("deleted", "old.py"),
            Change("renamed", "after.py", "before.py"),
        ])

    def test_stops_on_conflicts(self):
        with self.assertRaisesRegex(RepoError, "conflict"):
            parse_status("UU app.py\0")


class RealRepoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        git(self.root, "init")
        git(self.root, "config", "user.email", "me@example.com")

    def add_remote(self):
        git(self.root, "remote", "add", "origin", "https://example.com/repo.git")

    def test_requires_a_remote(self):
        with self.assertRaisesRegex(RepoError, "origin"):
            validate(self.root)

    def test_rejects_a_folder_inside_another_repo(self):
        self.add_remote()
        inner = self.root / "inner"
        inner.mkdir()
        with self.assertRaisesRegex(RepoError, "not its own git repo"):
            validate(inner)

    def test_checks_the_email(self):
        self.add_remote()
        validate(self.root, "ME@example.com")
        with self.assertRaisesRegex(RepoError, "email"):
            validate(self.root, "other@example.com")

    def test_preview_separates_safe_and_blocked_files(self):
        self.add_remote()
        (self.root / "app.py").write_text("print('hi')\n")
        (self.root / ".env").write_text("X=1\n")
        before = git(self.root, "status", "--porcelain")
        result = as_text(inspect(self.root))
        self.assertIn("feat: add app.py", result)
        self.assertIn(".env (environment file)", result)
        self.assertEqual(git(self.root, "status", "--porcelain"), before)

    def test_reads_staged_versions_not_the_disk(self):
        # Awkward contents: no final newline, empty, blank lines, not text.
        files = {
            "a.txt": b"one", "b c.txt": b"", "sub/d.txt": b"\n\nx\n", "e.bin": b"\0\xff",
        }
        (self.root / "sub").mkdir()
        git(self.root, "config", "core.autocrlf", "false")
        for path, content in files.items():
            (self.root / path).write_bytes(content)
        (self.root / "big.txt").write_bytes(b"x" * 50)
        git(self.root, "add", ".")
        (self.root / "a.txt").write_bytes(b"changed later")
        (self.root / "new.txt").write_bytes(b"not staged")
        self.assertEqual(
            staged_contents(self.root, 40), {**files, "big.txt": None}
        )

    def test_nothing_staged(self):
        (self.root / "new.txt").write_text("not staged")
        self.assertEqual(staged_contents(self.root, 40), {})


if __name__ == "__main__":
    unittest.main()
