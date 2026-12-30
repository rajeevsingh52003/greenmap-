import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from commit_agent import checks


class CheckPathTests(unittest.TestCase):
    def test_blocks_unsafe_paths(self):
        cases = {
            ".env": "environment file",
            "api/.env.local": "environment file",
            "certs/server.pem": "credentials file",
            "web/node_modules/x/index.js": "build output",
        }
        for path, reason in cases.items():
            with self.subTest(path=path):
                self.assertEqual(checks.check_path(path), reason)

    def test_allows_normal_paths(self):
        for path in ("src/app.py", ".env.example", "build.gradle", "docs/environment.md"):
            with self.subTest(path=path):
                self.assertIsNone(checks.check_path(path))


class CheckTextTests(unittest.TestCase):
    # Fake secrets are joined at runtime so scanners don't flag this file.
    def test_finds_secrets_without_repeating_them(self):
        fake = "hunter2" + "hunter2"
        samples = [
            "AKIA" + "A" * 16,
            "ghp_" + "a" * 36,
            "mongodb+srv://" + "user:" + fake + "@host/db",
            "pass" + f'word = "{fake}"',
            "const jwtSec" + f"ret = '{fake}'",
        ]
        for sample in samples:
            with self.subTest(sample=sample[:8]):
                reason = checks.check_text("first line\n" + sample)
                self.assertIn("line 2", reason)
                self.assertNotIn(fake, reason)

    def test_allows_reading_secrets_from_the_environment(self):
        self.assertIsNone(checks.check_text('password = os.environ["DB_PASSWORD"]'))


class CheckFileTests(unittest.TestCase):
    def test_blocks_large_files(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "data.csv").write_text("12345")
            with patch.object(checks, "MAX_BYTES", 4):
                self.assertEqual(
                    checks.check_file(Path(folder), "data.csv"), "larger than 10 MB"
                )

    def test_reports_size_before_any_other_reason(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "fake.pem").write_text("12345")
            with patch.object(checks, "MAX_BYTES", 4):
                self.assertEqual(
                    checks.check_file(Path(folder), "fake.pem"), checks.TOO_LARGE
                )


class CheckStagedTests(unittest.TestCase):
    def test_says_the_secret_is_in_the_staged_version(self):
        content = ("first line\nAKIA" + "A" * 16).encode()
        self.assertEqual(
            checks.check_staged("app.py", content),
            "possible AWS access key on line 2 of the staged version",
        )

    def test_checks_the_path_and_size_too(self):
        self.assertEqual(checks.check_staged(".env", b""), "environment file")
        self.assertEqual(checks.check_staged("a.csv", None), checks.STAGED_TOO_LARGE)
        self.assertIsNone(checks.check_staged("app.py", b"print('hi')\n"))


if __name__ == "__main__":
    unittest.main()
