"""Command line: preview the commits the agent would make."""

import argparse
import sys
from pathlib import Path

from .checks import check_file
from .planner import plan
from .repo import RepoError, changed_files, validate


def preview(root: Path, email: str | None = None) -> str:
    validate(root, email)
    safe, blocked = [], []
    for change in changed_files(root):
        reason = None if change.status == "deleted" else check_file(root, change.path)
        if reason:
            blocked.append((change, reason))
        else:
            safe.append(change)

    lines = [f"== {root.resolve().name}"]
    if not safe and not blocked:
        lines.append("Nothing to commit.")
    for number, commit in enumerate(plan(safe), start=1):
        lines.append(f"{number}. {commit.message}")
        lines.extend(f"     {c.status}: {c.path}" for c in commit.changes)
    if blocked:
        lines.append("Blocked:")
        lines.extend(f"     {c.path} ({reason})" for c, reason in blocked)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="commit-agent",
        description="Preview safe, well-grouped commits. Never changes your repos.",
    )
    parser.add_argument("repos", nargs="+", type=Path, help="project folders to check")
    parser.add_argument("--email", help="skip repos whose git user.email is different")
    args = parser.parse_args(argv)

    failed = False
    for root in args.repos:
        try:
            print(preview(root, args.email))
        except RepoError as error:
            failed = True
            print(f"== {root}\nSkipped: {error}", file=sys.stderr)
    return 1 if failed else 0
