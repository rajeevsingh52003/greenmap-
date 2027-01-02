"""Decide whether a file is safe to commit."""

import re
from pathlib import Path, PurePosixPath

MAX_BYTES = 10 * 1024 * 1024
TOO_LARGE = "larger than 10 MB"
STAGED_TOO_LARGE = "staged version is larger than 10 MB"
SIZE_REASONS = {TOO_LARGE, STAGED_TOO_LARGE}  # facts, so never a false alarm

BUILD_DIRS = {
    "node_modules", "build", "dist", "target", "__pycache__",
    ".venv", "venv", ".gradle", ".next", "coverage",
}
SECRET_NAMES = {"id_rsa", "id_ed25519", "credentials.json", ".npmrc", ".pypirc"}
SECRET_SUFFIXES = {".pem", ".key", ".jks", ".keystore", ".p12", ".pfx"}
ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}

SECRET_PATTERNS = {
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_\w{36,}|github_pat_\w{40,})"),
    "database login": re.compile(r"\b(?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql)://[^\s:/@]+:[^\s@]+@"),
    "hard-coded secret": re.compile(
        r"(?i)(?:secret|password|passwd|api_?key|token)[\"']?\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']"
    ),
}


def check_path(path: str) -> str | None:
    """Return why this path should be blocked, or None if it is fine."""
    p = PurePosixPath(path)
    name = p.name.lower()
    if (name == ".env" or name.startswith(".env.")) and name not in ENV_TEMPLATES:
        return "environment file"
    if name in SECRET_NAMES or p.suffix.lower() in SECRET_SUFFIXES:
        return "credentials file"
    if any(part.lower() in BUILD_DIRS for part in p.parts[:-1]):
        return "build output"
    if path.endswith("/"):  # git lists a repo inside this repo as a folder
        return "separate git repo"
    return None


def check_text(text: str) -> str | None:
    """Return the kind and line of the first secret found. Never the secret itself."""
    for number, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in SECRET_PATTERNS.items():
            if pattern.search(line):
                return f"possible {kind} on line {number}"
    return None


def check_file(root: Path, path: str) -> str | None:
    """Run every check on one changed file. Deleted files only need the path check."""
    full = root / path
    is_regular = full.is_file() and not full.is_symlink()
    # Size comes first: it is never a false alarm, so nothing may hide it.
    if is_regular and full.stat().st_size > MAX_BYTES:
        return TOO_LARGE
    reason = check_path(path)
    if reason or not is_regular:
        return reason
    return check_text(full.read_text(encoding="utf-8", errors="ignore"))


def check_staged(path: str, content: bytes | None) -> str | None:
    """Run every check on the staged version of a file. None means it was too large."""
    if content is None:
        return STAGED_TOO_LARGE
    reason = check_path(path)
    if reason:
        return reason
    reason = check_text(content.decode("utf-8", errors="ignore"))
    return f"{reason} of the staged version" if reason else None
