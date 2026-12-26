"""Read the state of a git repository. Nothing here changes the repository."""

import subprocess
from dataclasses import dataclass
from pathlib import Path


class RepoError(Exception):
    """The folder is not ready for the agent to use."""


@dataclass(frozen=True)
class Change:
    status: str  # "added", "modified", "deleted" or "renamed"
    path: str


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise RepoError(result.stderr.strip() or f"git {args[0]} failed")
    return result.stdout


def validate(root: Path, expected_email: str | None = None) -> None:
    """Check that root is the top of its own repo, with a remote and the right email."""
    if not root.is_dir():
        raise RepoError("folder does not exist")
    top = Path(git(root, "rev-parse", "--show-toplevel").strip())
    if top.resolve() != root.resolve():
        raise RepoError(f"not its own git repo (it belongs to {top})")
    if "origin" not in git(root, "remote").split():
        raise RepoError("no 'origin' remote")
    if expected_email:
        try:
            email = git(root, "config", "user.email").strip()
        except RepoError:
            email = ""
        if email.lower() != expected_email.lower():
            raise RepoError("git user.email does not match the expected email")


def parse_status(output: str) -> list[Change]:
    """Parse the output of `git status --porcelain -z`."""
    changes = []
    entries = iter(output.split("\0"))
    for entry in entries:
        if not entry:
            continue
        code, path = entry[:2], entry[3:]
        if "U" in code or code in {"AA", "DD"}:
            raise RepoError(f"unresolved merge conflict in {path}")
        if "R" in code or "C" in code:
            next(entries, None)  # the old path comes as its own entry
            status = "renamed" if "R" in code else "added"
        elif "D" in code:
            status = "deleted"
        elif code == "??" or "A" in code:
            status = "added"
        else:
            status = "modified"
        changes.append(Change(status, path))
    return changes


def changed_files(root: Path) -> list[Change]:
    return parse_status(git(root, "status", "--porcelain", "-z", "--untracked-files=all"))
