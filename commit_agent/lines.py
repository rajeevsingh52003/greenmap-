"""Count the lines each change adds and removes."""

from pathlib import Path

from .repo import Change, RepoError, git

# (added, removed), or None for a binary file, which has no lines to count.
LineCount = tuple[int, int] | None


def parse_numstat(output: str) -> dict[str, LineCount]:
    """Parse the output of `git diff --numstat -z`."""
    counts = {}
    entries = iter(output.split("\0"))
    for entry in entries:
        if not entry:
            continue
        added, removed, path = entry.split("\t", 2)
        if not path:  # a rename: the old and new paths come as their own entries
            next(entries)
            path = next(entries)
        counts[path] = None if added == "-" else (int(added), int(removed))
    return counts


def count_new_file(path: Path) -> LineCount:
    """Count a file git does not track yet, the same way git would."""
    if path.is_symlink():
        return (1, 0)  # git stores a link as one line holding its target
    if not path.is_file():
        return None
    content = path.read_bytes()
    if b"\0" in content[:8000]:  # git's own test for a binary file
        return None
    unfinished = bool(content) and not content.endswith(b"\n")
    return (content.count(b"\n") + unfinished, 0)


def count_lines(root: Path, changes: list[Change]) -> dict[Change, LineCount]:
    """Compare the files on disk with the last commit."""
    if not changes:
        return {}
    try:
        base = git(root, "rev-parse", "--verify", "--quiet", "HEAD").strip()
    except RepoError:
        # No commits yet, so compare with git's id for an empty folder.
        base = git(root, "hash-object", "-t", "tree", "--stdin").strip()

    def numstat(renames: str) -> dict[str, LineCount]:
        return parse_numstat(git(
            root, "diff", "--numstat", "-z", renames, "--no-ext-diff",
            "--no-textconv", base, "--",
        ))

    tracked = numstat("--no-renames")
    renamed = {}
    if any(change.status == "renamed" for change in changes):
        renamed = numstat("--find-renames")
    # git diff leaves out files that were never added, so those are counted here.
    untracked = set(
        git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    )
    counts = {}
    for change in changes:
        if change.status == "added" and change.path in untracked:
            counts[change] = count_new_file(root / change.path)
        else:
            source = renamed if change.status == "renamed" else tracked
            # Missing means the file on disk is the same as in the last commit.
            counts[change] = source.get(change.path, (0, 0))
    return counts
