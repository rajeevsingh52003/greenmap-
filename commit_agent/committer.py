"""Make one planned commit. This is the only module that changes a repository."""

import os
import tempfile
from pathlib import Path

from . import checks
from .ignore import is_ignored, load as load_ignore
from .planner import PlannedCommit
from .repo import RepoError, git, git_bytes, staged_contents

# Git keeps one of these while it is in the middle of something else.
UNFINISHED = (
    "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply",
)


def check_ready(root: Path) -> None:
    for name in UNFINISHED:
        if (root / git(root, "rev-parse", "--git-path", name).strip()).exists():
            raise RepoError("finish or abort the current merge, rebase or pick first")


def has_commits(root: Path) -> bool:
    try:
        git(root, "rev-parse", "--verify", "--quiet", "HEAD")
    except RepoError:
        return False
    return True


def entries(listing: str, paths: set[str]) -> dict[str, str]:
    """Pick paths out of `git ls-files -s -z` or `git ls-tree -r -z`."""
    records = (record for record in listing.split("\0") if record)
    found = ((record.split("\t", 1)[1], record) for record in records)
    return {path: record for path, record in found if path in paths}


def send(root: Path, items: list[str], *args: str, env: dict | None = None) -> None:
    """Pass items to `git update-index` on stdin, so names are never misread."""
    if items:
        data = "".join(f"{item}\0" for item in items).encode()
        git_bytes(root, "update-index", "-z", *args, stdin=data, env=env)


def make_commit(root: Path, commit: PlannedCommit) -> str:
    """Commit the planned files as they are on disk. Return the short commit id.

    The commit is built in a temporary index (git's list of staged files). So other
    staged files are left out, and nothing changes if the commit fails.
    """
    check_ready(root)
    written = [c.path for c in commit.changes if c.status != "deleted"]
    removed = [c.path for c in commit.changes if c.status == "deleted"]
    removed += [c.old_path for c in commit.changes if c.old_path]
    paths = {*written, *removed}

    with tempfile.TemporaryDirectory() as folder:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(folder).resolve() / "index")}
        if has_commits(root):
            git(root, "read-tree", "HEAD", env=env)
        send(root, removed, "--force-remove", "--stdin", env=env)
        # Start from what is staged, to keep a file's "executable" setting on Windows.
        staged = entries(git(root, "ls-files", "-s", "-z"), set(written))
        send(root, list(staged.values()), "--index-info", env=env)
        send(root, written, "--add", "--replace", "--stdin", env=env)

        if not git(root, "diff", "--cached", "--name-only", env=env):
            raise RepoError("these files no longer differ from the last commit")
        check_contents(root, env)
        git(root, "commit", "--quiet", "-m", commit.message, env=env)

    try:
        update_staged(root, paths)
    except RepoError as error:
        raise RepoError(
            f"the commit was made, but the staged files were not updated: {error}"
        ) from error
    return git(root, "rev-parse", "--short", "HEAD").strip()


def check_contents(root: Path, env: dict) -> None:
    """Scan exactly what will be committed: files can change after the preview."""
    patterns = load_ignore(root)
    for path, content in staged_contents(root, checks.MAX_BYTES, env).items():
        reason = checks.check_staged(path, content)
        if reason and (
            reason in checks.SIZE_REASONS or not is_ignored(path, patterns)
        ):
            raise RepoError(f"{path} is not safe any more ({reason})")


def update_staged(root: Path, paths: set[str]) -> None:
    """Make the user's own index match the new commit, for these paths only."""
    now = entries(git(root, "ls-tree", "-r", "-z", "HEAD"), paths)
    no_id = "0" * len(git(root, "rev-parse", "HEAD").strip())
    gone = [f"0 {no_id}\t{path}" for path in sorted(paths - now.keys())]
    send(root, gone + list(now.values()), "--index-info")
