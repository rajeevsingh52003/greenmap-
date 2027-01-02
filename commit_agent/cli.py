"""Command line: preview the planned commits, or make them one by one."""

import argparse
import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from . import checks
from .committer import make_commit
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


def commit_lines(report: Report, number: int, commit: PlannedCommit) -> list[str]:
    added, removed, binary = total_lines(report, commit)
    size = f"+{added} -{removed}" + (f", {binary} binary" if binary else "")
    return [
        f"{number}. {commit.message} ({size})",
        *(f"     {c.status}: {c.path}" for c in commit.changes),
    ]


def warning_lines(report: Report) -> list[str]:
    lines = []
    if report.blocked:
        lines.append("Blocked:")
        lines.extend(f"     {c.path} ({reason})" for c, reason in report.blocked)
    if report.allowed:
        lines.append(f"Allowed by {IGNORE_FILE}:")
        lines.extend(f"     {c.path} ({reason})" for c, reason in report.allowed)
    return lines


def as_text(report: Report) -> str:
    lines = [f"== {report.name}"]
    if not report.commits and not report.blocked:
        lines.append("Nothing to commit.")
    for number, commit in enumerate(report.commits, start=1):
        lines.extend(commit_lines(report, number, commit))
    lines.extend(warning_lines(report))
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


def ask() -> str:
    """Return "y", "n" or "q". Only a clear yes makes a commit."""
    while True:
        try:
            answer = input("Make this commit? [y/N/q] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return "q"  # no one is there to say yes
        if answer in {"y", "yes"}:
            return "y"
        if answer in {"", "n", "no"}:
            return "n"
        if answer in {"q", "quit"}:
            return "q"
        print("Type y for yes, n for no, or q to quit.")


def commit_repo(root: Path, report: Report) -> tuple[bool, bool]:
    """Ask about each planned commit. Return (every commit worked, user quit)."""
    print("\n".join([f"== {report.name}", *warning_lines(report)]))
    if not report.commits:
        print("Nothing to commit.")
    worked = True
    for number, commit in enumerate(report.commits, start=1):
        print("\n".join(commit_lines(report, number, commit)))
        answer = ask()
        if answer == "q":
            return worked, True
        if answer == "n":
            print("Skipped.")
            continue
        try:
            print(f"Committed {make_commit(root, commit)}.")
        except RepoError as error:
            worked = False
            print(f"Commit problem: {error}", file=sys.stderr)
    return worked, False


def add_repo_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("repos", nargs="*", type=Path, help="project folders to check")
    parser.add_argument("--email", help="skip repos whose git user.email is different")
    parser.add_argument("--config", type=Path, help="JSON file with repos and email")


def read_repo_options(
    parser: argparse.ArgumentParser, args: argparse.Namespace
) -> tuple[list[Path], str | None]:
    try:
        config = load(args.config) if args.config else Config()
    except ConfigError as error:
        parser.error(str(error))
    # Anything typed on the command line wins over the config file.
    repos = args.repos or list(config.repos)
    if not repos:
        parser.error("name at least one project folder, or list them in a --config file")
    return repos, args.email or config.email


def commit_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="commit-agent commit",
        description="Ask about each planned commit, then make it. Never pushes.",
    )
    add_repo_options(parser)
    repos, email = read_repo_options(parser, parser.parse_args(argv))
    failed = False
    for root in repos:
        try:
            report = inspect(root, email)
        except RepoError as error:
            failed = True
            print(f"== {root}\nSkipped: {error}", file=sys.stderr)
            continue
        worked, quit_now = commit_repo(root, report)
        failed = failed or not worked
        if quit_now:
            break
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["commit"]:
        return commit_main(argv[1:])
    parser = argparse.ArgumentParser(
        prog="commit-agent",
        description="Preview safe, well-grouped commits. Changes nothing.",
        epilog="To make the commits, asking before each one: commit-agent commit FOLDER",
    )
    add_repo_options(parser)
    parser.add_argument("--json", action="store_true", help="print the preview as JSON")
    parser.add_argument(
        "--test", action="store_true",
        help="also run each project's tests (this runs the project's own code)",
    )
    args = parser.parse_args(argv)
    repos, email = read_repo_options(parser, args)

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
