import tempfile
import unittest
from pathlib import Path

from commit_agent.lines import count_lines, parse_numstat
from commit_agent.repo import changed_files, git


class ParseNumstatTests(unittest.TestCase):
    def test_reads_text_binary_and_renamed_files(self):
        output = "3\t1\tapp.py\0-\t-\tlogo.png\0002\t0\t\0old.py\0new.py\0"
        self.assertEqual(
            parse_numstat(output),
            {"app.py": (3, 1), "logo.png": None, "new.py": (2, 0)},
        )


class CountLinesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        git(self.root, "init")
        git(self.root, "config", "user.email", "me@example.com")
        git(self.root, "config", "user.name", "Me")
        git(self.root, "config", "commit.gpgsign", "false")
        git(self.root, "config", "core.autocrlf", "false")

    def write(self, path, content):
        (self.root / path).write_bytes(content)

    def commit(self):
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "start")

    def count(self):
        counts = count_lines(self.root, changed_files(self.root))
        return {(c.status, c.path): lines for c, lines in counts.items()}

    def test_new_files_match_what_git_counts_once_added(self):
        self.write("a.txt", b"one\ntwo\n")
        self.write("b c.txt", b"no newline at the end")
        self.write("empty.txt", b"")
        self.write("logo.png", b"\x89PNG\0\n\n")
        expected = {
            ("added", "a.txt"): (2, 0),
            ("added", "b c.txt"): (1, 0),
            ("added", "empty.txt"): (0, 0),
            ("added", "logo.png"): None,
        }
        self.assertEqual(self.count(), expected)
        git(self.root, "add", ".")  # still no commits, but git now does the counting
        self.assertEqual(self.count(), expected)

    def test_counts_staged_and_unstaged_edits_together(self):
        self.write("app.py", b"1\n2\n3\n")
        self.write("old.py", b"1\n2\n")
        self.commit()
        self.write("app.py", b"1\n2\n3\n4\n")
        git(self.root, "add", ".")
        self.write("app.py", b"2\n3\n4\n5\n")
        (self.root / "old.py").unlink()
        self.assertEqual(
            self.count(),
            {("modified", "app.py"): (2, 1), ("deleted", "old.py"): (0, 2)},
        )

    def test_rename_counts_only_the_edited_lines(self):
        self.write("before.py", b"".join(b"line %d\n" % n for n in range(20)))
        self.commit()
        git(self.root, "mv", "before.py", "after.py")
        with (self.root / "after.py").open("ab") as file:
            file.write(b"extra\n")
        self.assertEqual(self.count(), {("renamed", "after.py"): (1, 0)})

    def test_file_removed_from_git_but_kept_on_disk(self):
        self.write("notes.txt", b"1\n2\n")
        self.commit()
        git(self.root, "rm", "--cached", "notes.txt")
        self.assertEqual(
            self.count(),
            {("deleted", "notes.txt"): (0, 2), ("added", "notes.txt"): (2, 0)},
        )

    def test_staged_edit_that_was_undone_on_disk(self):
        self.write("app.py", b"1\n")
        self.commit()
        self.write("app.py", b"2\n")
        git(self.root, "add", ".")
        self.write("app.py", b"1\n")
        self.assertEqual(self.count(), {("modified", "app.py"): (0, 0)})


if __name__ == "__main__":
    unittest.main()
