import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from commit_agent import runner
from commit_agent.runner import find_program, run_tests, status_of


class RunnerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_code(self, code, **options):
        return run_tests(self.root, ("python", "-c", code), **options)

    def test_passed(self):
        result = self.run_code("pass")
        self.assertEqual((result.status, result.exit_code), (runner.PASSED, 0))
        self.assertTrue(result.ok)

    def test_failed_keeps_the_exit_code(self):
        result = self.run_code("raise SystemExit(3)")
        self.assertEqual((result.status, result.exit_code), (runner.FAILED, 3))
        self.assertFalse(result.ok)

    def test_exit_code_5_means_no_tests_only_for_python(self):
        self.assertEqual(status_of(("python", "-m", "pytest"), 5), runner.NO_TESTS)
        self.assertEqual(status_of(("npm", "test"), 5), runner.FAILED)

    def test_runs_in_the_project_folder_with_ci_set(self):
        with patch.dict("os.environ"):
            runner.os.environ.pop("CI", None)
            self.run_code("import os; open('ci.txt', 'w').write(os.environ['CI'])")
        self.assertEqual((self.root / "ci.txt").read_text(), "true")

    def test_timeout_also_stops_child_processes(self):
        # The child would write this file if it were still running after the timeout.
        child = "import time; time.sleep(4); open('late.txt', 'w').close()"
        code = (
            "import subprocess, sys; open('started.txt', 'w').close(); "
            f"subprocess.run([sys.executable, '-c', {child!r}])"
        )
        start = time.monotonic()
        result = self.run_code(code, timeout=2)
        self.assertEqual((result.status, result.exit_code), (runner.TIMED_OUT, None))
        self.assertFalse(result.ok)
        self.assertTrue((self.root / "started.txt").exists())
        time.sleep(max(0, start + 7 - time.monotonic()))
        self.assertFalse((self.root / "late.txt").exists())

    def test_missing_program(self):
        result = run_tests(self.root, ("no-such-program-here", "test"))
        self.assertEqual(result.status, runner.NOT_STARTED)
        self.assertFalse(result.ok)

    def test_wrapper_is_found_inside_the_project(self):
        self.assertIsNone(find_program(self.root, "./gradlew"))
        (self.root / "gradlew").write_text("")
        self.assertEqual(
            Path(find_program(self.root, "./gradlew")), self.root.resolve() / "gradlew"
        )


if __name__ == "__main__":
    unittest.main()
