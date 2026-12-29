"""Command line: preview the commits the agent would make."""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from .checks import TOO_LARGE, check_file
from .config import Config, ConfigError, load
from .ignore import IGNORE_FILE, is_ignored, load as load_ignore
from .planner import PlannedCommit, plan
from .repo import Change, RepoError, changed_files, validate


@dataclass(frozen=True)
class Report:
    """What the agent found in one repo, before it is turned into text or JSON."""

    name: str
    commits: list[PlannedCommit]
    blocked: list[tuple[Change, str]]
    allowed: list[tuple[Change, str]]  # warnings the project chose to ignore


def inspect(root: Path, email: str | None = None) -> Report:
    validate(root, email)
    patterns = load_ignore(root)
    safe, blocked, allowed = [], [], []
    for change in changed_files(root):
        reason = None if change.status == "deleted" else check_file(root, change.path)
        if reason and (reason == TOO_LARGE or not is_ignored(change.path, patterns)):
            blocked.append((change, reason))
            continue
        if reason:
            allowed.append((change, reason))
        safe.append(change)
    return Report(root.resolve().name, plan(safe), blocked, allowed)


def as_text(report: Report) -> str:
    lines = [f"== {report.name}"]
    if not report.commits and not report.blocked:
        lines.append("Nothing to commit.")
    for number, commit in enumerate(report.commits, start=1):
        lines.append(f"{number}. {commit.message}")
        lines.extend(f"     {c.status}: {c.path}" for c in commit.changes)
    if report.blocked:
        lines.append("Blocked:")
        lines.extend(f"     {c.path} ({reason})" for c, reason in report.blocked)
    if report.allowed:
        lines.append(f"Allowed by {IGNORE_FILE}:")
        lines.extend(f"     {c.path} ({reason})" for c, reason in report.allowed)
    return "\n".join(lines)


def as_dict(report: Report) -> dict:
    return {
        "name": report.name,
        "commits": [
            {
                "message": commit.message,
                "files": [{"status": c.status, "path": c.path} for c in commit.changes],
            }
            for commit in report.commits
        ],
        "blocked": [
            {"status": c.status, "path": c.path, "reason": reason}
            for c, reason in report.blocked
        ],
        "allowed": [
            {"status": c.status, "path": c.path, "reason": reason}
            for c, reason in report.allowed
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="commit-agent",
        description="Preview safe, well-grouped commits. Never changes your repos.",
    )
    parser.add_argument("repos", nargs="*", type=Path, help="project folders to check")
    parser.add_argument("--email", help="skip repos whose git user.email is different")
    parser.add_argument("--config", type=Path, help="JSON file with repos and email")
    parser.add_argument("--json", action="store_true", help="print the preview as JSON")
    args = parser.parse_args(argv)

    try:
        config = load(args.config) if args.config else Config()
    except ConfigError as error:
        parser.error(str(error))
    # Anything typed on the command line wins over the config file.
    repos = args.repos or config.repos
    email = args.email or config.email
    if not repos:
        parser.error("name at least one project folder, or list them in a --config file")

    failed = False
    results = []
    for root in repos:
        try:
            report = inspect(root, email)
        except RepoError as error:
            failed = True
            print(f"== {root}\nSkipped: {error}", file=sys.stderr)
            results.append({"repo": str(root), "error": str(error)})
            continue
        if args.json:
            results.append({"repo": str(root), **as_dict(report)})
        else:
            print(as_text(report))
    if args.json:
        # One list for all repos, so the whole output is a single JSON document.
        print(json.dumps(results, indent=2))
    return 1 if failed else 0
