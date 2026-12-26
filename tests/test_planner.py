import unittest

from commit_agent.planner import categorize, plan
from commit_agent.repo import Change


class PlannerTests(unittest.TestCase):
    def test_categorize(self):
        cases = {
            "README.md": "docs",
            "requirements.txt": "chore",
            "tests/helpers.py": "test",
            "src/App.test.js": "test",
            "src/App.js": "code",
        }
        for path, kind in cases.items():
            with self.subTest(path=path):
                self.assertEqual(categorize(path), kind)

    def test_groups_by_kind_and_folder(self):
        commits = plan([
            Change("added", "src/a.py"),
            Change("added", "src/b.py"),
            Change("modified", "README.md"),
            Change("deleted", "tests/test_old.py"),
        ])
        self.assertEqual(
            {c.message for c in commits},
            {"feat: add 2 files in src", "docs: update README.md", "test: remove test_old.py"},
        )

    def test_no_changes_means_no_commits(self):
        self.assertEqual(plan([]), [])


if __name__ == "__main__":
    unittest.main()
