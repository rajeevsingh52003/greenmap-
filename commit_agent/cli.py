"""Command line: preview the commits the agent would make."""

import argparse
import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from . import checks
from .config import Config, ConfigError, load
from .detect import Command, find_commands
from .ignore import IGNORE_FILE, is_ignored, load as load_ignore
from .lines import LineCount, count_lines
from .planner import PlannedCommit, plan
from .repo import Change, RepoError, changed_files, staged_contents, validate
from .runner import TestResult, run_tests


@dataclass(frozen=True)
class Report:
    """What the agent found in one repo, before it is turned into text or JSON."""

    name: str
    commits: list[PlannedCommit]
    blocked: list[tuple[Change, str]]
    allowed: list[tuple[Change, str]]  # warnings the project chose to ignore
    lines: dict[Change, LineCount]
    tests: tuple[Command, ...]  # how to run the project's tests
    results: tuple[TestResult, ...] = ()  # empty unless --test was used


def find_problem(
    root: Path, change: Change, staged: dict[str, bytes | None]
) -> str | None:
    """Check a file on disk and, if it is staged, the version git would commit."""
    reasons = []
    if change.status != "deleted":
        reasons.append(checks.check_file(root, change.path))
    # A file deleted from disk can still have a staged version.
    if change.path in staged:
        reasons.append(checks.check_staged(change.path, staged[change.path]))
    found = [reason for reason in reasons if reason]
    # Size wins, because it is the one reason .commitagentignore cannot allow.
    found.sort(key=lambda reason: reason not in checks.SIZE_REASONS)
    return found[0] if found else None


def inspect(root: Path, email: str | None = None) -> Report:
    validate(root, email)
    patterns = load_ignore(root)
    staged = staged_contents(root, checks.MAX_BYTES)
    safe, blocked, allowed = [], [], []
    for change in changed_files(root):
        reason = find_problem(root, change, staged)
        if reason and (
            reason in checks.SIZE_REASONS or not is_ignored(change.path, patterns)
        ):
            blocked.append((change, reason))
            continue
        if reason:
            allowed.append((change, reason))
        safe.append(change)
    return Report(
        root.resolve().name, plan(safe), blocked, allowed, count_lines(root, safe),
        find_commands(root),
    )


def with_test_results(root: Path, report: Report) -> Report:
    """Run every test command. Slow, and it runs the project's own code."""
    results = []
    for command in report.tests:
        # Goes to stderr, so it never mixes with the JSON.
        print(f"Running {' '.join(command)} in {report.name}...", file=sys.stderr)
        results.append(run_tests(root, command))
    return replace(report, results=tuple(results))


def total_lines(report: Report, commit: PlannedCommit) -> tuple[int, int, int]:
    """Return the lines added, the lines removed and the number of binary files."""
    counts = [report.lines[change] for change in commit.changes]
    text = [count for count in counts if count is not None]
    return (
        sum(added for added, _ in text),
        sum(removed for _, removed in text),
        len(counts) - len(text),
    )


def as_text(report: Report) -> str:
    lines = [f"== {report.name}"]
    if not report.commits and not report.blocked:
        lines.append("Nothing to commit.")
    for number, commit in enumerate(report.commits, start=1):
        added, removed, binary = total_lines(report, commit)
        size = f"+{added} -{removed}" + (f", {binary} binary" if binary else "")
        lines.append(f"{number}. {commit.message} ({size})")
        lines.extend(f"     {c.status}: {c.path}" for c in commit.changes)
    if report.blocked:
        lines.append("Blocked:")
        lines.extend(f"     {c.path} ({reason})" for c, reason in report.blocked)
    if report.allowed:
        lines.append(f"Allowed by {IGNORE_FILE}:")
        lines.extend(f"     {c.path} ({reason})" for c, reason in report.allowed)
    results = {result.command: result for result in report.results}
    for command in report.tests:
        line = f"Test command: {' '.join(command)}"
        if command in results:
            result = results[command]
            line += f" ({result.status}, {result.seconds:.1f}s)"
        lines.append(line)
    return "\n".join(lines)


def commit_as_dict(report: Report, commit: PlannedCommit) -> dict:
    added, removed, _ = total_lines(report, commit)
    files = []
    for change in commit.changes:
        # Binary files get null, so they are not mistaken for "no lines changed".
        file_added, file_removed = report.lines[change] or (None, None)
        files.append({
            "status": change.status,
            "path": change.path,
            "lines_added": file_added,
            "lines_removed": file_removed,
        })
    return {
        "message": commit.message,
        "lines_added": added,
        "lines_removed": removed,
        "files": files,
    }


def as_dict(report: Report) -> dict:
    return {
        "name": report.name,
        "commits": [commit_as_dict(report, commit) for commit in report.commits],
        "blocked": [
            {"status": c.status, "path": c.path, "reason": reason}
            for c, reason in report.blocked
        ],
        "allowed": [
            {"status": c.status, "path": c.path, "reason": reason}
            for c, reason in report.allowed
        ],
        "test_commands": [" ".join(command) for command in report.tests],
        "test_results": [
            {
                "command": " ".join(result.command),
                "status": result.status,
                "exit_code": result.exit_code,
                "seconds": round(result.seconds, 1),
            }
            for result in report.results
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="commit-agent",
        description="Preview safe, well-grouped commits. Never commits or pushes.",
    )
    parser.add_argument("repos", nargs="*", type=Path, help="project folders to check")
    parser.add_argument("--email", help="skip repos whose git user.email is different")
    parser.add_argument("--config", type=Path, help="JSON file with repos and email")
    parser.add_argument("--json", action="store_true", help="print the preview as JSON")
    parser.add_argument(
        "--test", action="store_true",
        help="also run each project's tests (this runs the project's own code)",
    )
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
        if args.test:
            report = with_test_results(root, report)
            failed = failed or not all(result.ok for result in report.results)
        if args.json:
            results.append({"repo": str(root), **as_dict(report)})
        else:
            print(as_text(report))
    if args.json:
        # One list for all repos, so the whole output is a single JSON document.
        print(json.dumps(results, indent=2))
    return 1 if failed else 0
