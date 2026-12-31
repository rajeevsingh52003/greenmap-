"""Work out how a project runs its tests, from the files in its top folder.

Nothing is run here. The commands are only shown in the preview.
"""

import json
import os
import re
from pathlib import Path

Command = tuple[str, ...]

PYTEST_FILES = ("pyproject.toml", "setup.cfg", "tox.ini")
GRADLE_FILES = (
    "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts",
)
NODE_LOCK_FILES = (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"))
# `npm init` writes a test script that only prints this and fails.
NPM_PLACEHOLDER = "no test specified"


def read(path: Path) -> str:
    """Return the text of a file, or nothing if it is missing or unreadable."""
    try:
        # utf-8-sig also accepts the hidden marker some Windows editors add.
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def uses_pytest(root: Path) -> bool:
    if any((root / name).is_file() for name in ("pytest.ini", "conftest.py")):
        return True
    files = [root / name for name in PYTEST_FILES]
    files += root.glob("requirements*.txt")
    lines = (line for path in files for line in read(path).splitlines())
    return any(re.search(r"\bpytest\b", line.split("#")[0]) for line in lines)


def python_command(root: Path) -> Command | None:
    if uses_pytest(root):
        return ("python", "-m", "pytest")
    if any(root.glob("test_*.py")):
        return ("python", "-m", "unittest")
    for name in ("tests", "test"):
        folder = root / name
        if (folder / "conftest.py").is_file():
            return ("python", "-m", "pytest")
        if any(folder.rglob("test_*.py")):
            if (folder / "__init__.py").is_file():
                return ("python", "-m", "unittest")
            # Plain unittest only looks inside folders that are packages.
            return ("python", "-m", "unittest", "discover", "-s", name)
    return None


def node_command(root: Path) -> Command | None:
    try:
        data = json.loads(read(root / "package.json"))
    except ValueError:  # missing, empty or broken
        return None
    scripts = data.get("scripts") if isinstance(data, dict) else None
    script = scripts.get("test") if isinstance(scripts, dict) else None
    if not isinstance(script, str) or not script.strip() or NPM_PLACEHOLDER in script:
        return None
    for lock_file, tool in NODE_LOCK_FILES:
        if (root / lock_file).is_file():
            return (tool, "test")
    return ("npm", "test")


def gradle_command(root: Path, windows: bool = os.name == "nt") -> Command | None:
    if not any((root / name).is_file() for name in GRADLE_FILES):
        return None
    # The wrapper uses the Gradle version the project was made for.
    wrapper = "gradlew.bat" if windows else "gradlew"
    if (root / wrapper).is_file():
        return (".\\gradlew.bat" if windows else "./gradlew", "test")
    return ("gradle", "test")


def find_commands(root: Path) -> tuple[Command, ...]:
    """Return every command found, because one repo can mix languages."""
    found = (python_command(root), node_command(root), gradle_command(root))
    return tuple(command for command in found if command)
