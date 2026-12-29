import tempfile
import unittest
from pathlib import Path

from commit_agent import ignore
from commit_agent.repo import RepoError


class MatchTests(unittest.TestCase):
    def test_matches(self):
        cases = [
            ("docs/setup.md", "docs/setup.md"),
            ("docs/setup.md", "/docs/setup.md"),
            ("tests/fake.pem", "tests/*.pem"),
            ("tests/certs/a/fake.pem", "tests/certs/"),
            ("app/[id].js", "app/[id].js"),
        ]
        for path, pattern in cases:
            with self.subTest(path=path, pattern=pattern):
                self.assertTrue(ignore.matches(path, pattern))

    def test_does_not_match_more_than_was_asked(self):
        cases = [
            ("certs/server.pem", "*.pem"),
            ("tests/certs/fake.pem", "tests/*.pem"),
            ("tests/certs/fake.pem", "tests/certs"),
            ("other/tests/fake.pem", "tests/"),
            ("tests", "tests/"),
            ("tests2/fake.pem", "tests/"),
            ("app.py", "/"),
        ]
        for path, pattern in cases:
            with self.subTest(path=path, pattern=pattern):
                self.assertFalse(ignore.matches(path, pattern))


class LoadTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_missing_file_means_no_patterns(self):
        self.assertEqual(ignore.load(self.root), ())

    def test_skips_comments_and_blank_lines(self):
        text = "# fake keys\n\n  tests/*.pem  \ndocs/\n"
        (self.root / ignore.IGNORE_FILE).write_text(text, encoding="utf-8-sig")
        self.assertEqual(ignore.load(self.root), ("tests/*.pem", "docs/"))

    def test_unreadable_file_is_reported(self):
        (self.root / ignore.IGNORE_FILE).write_bytes(b"\xff\xfe\xff")
        with self.assertRaises(RepoError):
            ignore.load(self.root)


if __name__ == "__main__":
    unittest.main()
