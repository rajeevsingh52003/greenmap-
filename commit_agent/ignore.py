"""Read .commitagentignore: files whose warnings are known false alarms."""

from fnmatch import fnmatchcase
from pathlib import Path

from .repo import RepoError

IGNORE_FILE = ".commitagentignore"


def parse(text: str) -> tuple[str, ...]:
    """Return one pattern per line, without blank lines and # comments."""
    lines = (line.strip() for line in text.splitlines())
    return tuple(line for line in lines if line and not line.startswith("#"))


def load(root: Path) -> tuple[str, ...]:
    try:
        # utf-8-sig also accepts the hidden marker some Windows editors add.
        return parse((root / IGNORE_FILE).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return ()
    except (OSError, UnicodeDecodeError) as error:
        raise RepoError(f"cannot read {IGNORE_FILE}: {error}") from error


def matches(path: str, pattern: str) -> bool:
    """Compare from the project root, one folder at a time.

    Going folder by folder means `*` never crosses a `/`, so a short pattern
    cannot switch off warnings in places the user did not think about.
    """
    wanted = pattern.strip("/").split("/")
    parts = path.split("/")
    if pattern.endswith("/"):
        # A folder pattern covers everything inside that folder.
        if len(parts) <= len(wanted):
            return False
        parts = parts[:len(wanted)]
    return len(parts) == len(wanted) and all(
        part == want or fnmatchcase(part, want) for part, want in zip(parts, wanted)
    )


def is_ignored(path: str, patterns: tuple[str, ...]) -> bool:
    return any(matches(path, pattern) for pattern in patterns)
