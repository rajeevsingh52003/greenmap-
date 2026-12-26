"""Group changed files into small commits and suggest a message for each."""

from dataclasses import dataclass
from pathlib import PurePosixPath

from .repo import Change

DOC_SUFFIXES = {".md", ".rst", ".txt"}
CONFIG_NAMES = {
    ".gitignore", "package.json", "package-lock.json", "pyproject.toml",
    "requirements.txt", "pom.xml",
}
VERBS = {"added": "add", "modified": "update", "deleted": "remove", "renamed": "rename"}


@dataclass(frozen=True)
class PlannedCommit:
    message: str
    changes: tuple[Change, ...]


def categorize(path: str) -> str:
    p = PurePosixPath(path)
    name = p.name.lower()
    if name in CONFIG_NAMES:
        return "chore"
    if (
        any(part.lower() in {"test", "tests", "__tests__"} for part in p.parts[:-1])
        or name.startswith("test_")
        or ".test." in name
        or ".spec." in name
    ):
        return "test"
    if p.suffix.lower() in DOC_SUFFIXES:
        return "docs"
    return "code"


def describe(kind: str, area: str, changes: list[Change]) -> str:
    statuses = {c.status for c in changes}
    verb = VERBS[statuses.pop()] if len(statuses) == 1 else "update"
    if kind == "code":
        # Only a person or a model can tell a fix from a refactor, so stay neutral.
        kind = "feat" if verb == "add" else "chore"
    if len(changes) == 1:
        subject = PurePosixPath(changes[0].path).name
    else:
        subject = f"{len(changes)} files in {area or 'project root'}"
    return f"{kind}: {verb} {subject}"


def plan(changes: list[Change]) -> list[PlannedCommit]:
    groups: dict[tuple[str, str], list[Change]] = {}
    for change in sorted(changes, key=lambda c: c.path):
        parts = PurePosixPath(change.path).parts
        area = parts[0] if len(parts) > 1 else ""
        groups.setdefault((categorize(change.path), area), []).append(change)
    return [
        PlannedCommit(describe(kind, area, items), tuple(items))
        for (kind, area), items in groups.items()
    ]
