import json
import tempfile
import unittest
from pathlib import Path

from commit_agent.detect import (
    find_commands, gradle_command, node_command, python_command,
)

PYTEST = ("python", "-m", "pytest")
UNITTEST = ("python", "-m", "unittest")


class DetectTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_package(self, script):
        self.write("package.json", json.dumps({"scripts": {"test": script}}))

    def test_nothing_found(self):
        self.write("app.py")
        self.assertEqual(find_commands(self.root), ())

    def test_pytest_named_in_a_project_file(self):
        self.write("requirements-dev.txt", "# pytest later\n")
        self.assertIsNone(python_command(self.root))
        self.write("requirements-dev.txt", "requests\npytest>=8\n")
        self.assertEqual(python_command(self.root), PYTEST)

    def test_conftest_means_pytest(self):
        self.write("tests/test_app.py")
        self.write("tests/conftest.py")
        self.assertEqual(python_command(self.root), PYTEST)

    def test_unittest_in_the_top_folder(self):
        self.write("test_app.py")
        self.assertEqual(python_command(self.root), UNITTEST)

    def test_unittest_folder_with_and_without_init(self):
        self.write("tests/test_app.py")
        self.assertEqual(
            python_command(self.root), (*UNITTEST, "discover", "-s", "tests")
        )
        self.write("tests/__init__.py")
        self.assertEqual(python_command(self.root), UNITTEST)

    def test_node_tool_follows_the_lock_file(self):
        self.write_package("vitest run")
        self.assertEqual(node_command(self.root), ("npm", "test"))
        self.write("yarn.lock")
        self.assertEqual(node_command(self.root), ("yarn", "test"))
        self.write("pnpm-lock.yaml")
        self.assertEqual(node_command(self.root), ("pnpm", "test"))

    def test_node_without_a_real_test_script(self):
        self.write_package('echo "Error: no test specified" && exit 1')
        self.assertIsNone(node_command(self.root))
        for text in ("{", "[]", "{}", '{"scripts": []}', '{"scripts": {"test": 1}}'):
            with self.subTest(text=text):
                self.write("package.json", text)
                self.assertIsNone(node_command(self.root))

    def test_gradle_prefers_the_wrapper_for_this_system(self):
        self.write("build.gradle.kts")
        self.assertEqual(gradle_command(self.root), ("gradle", "test"))
        self.write("gradlew")
        self.assertEqual(gradle_command(self.root, windows=False), ("./gradlew", "test"))
        self.assertEqual(gradle_command(self.root, windows=True), ("gradle", "test"))
        self.write("gradlew.bat")
        self.assertEqual(
            gradle_command(self.root, windows=True), (".\\gradlew.bat", "test")
        )

    def test_mixed_project_lists_every_command(self):
        self.write("test_app.py")
        self.write_package("jest")
        self.assertEqual(find_commands(self.root), (UNITTEST, ("npm", "test")))


if __name__ == "__main__":
    unittest.main()
