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
    old_path: str | None = None  # only for a renamed file


def git_bytes(
    root: Path, *args: str, stdin: bytes = b"", env: dict | None = None
) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(root), *args], input=stdin, capture_output=True, env=env
    )
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip()
        raise RepoError(message or f"git {args[0]} failed")
    return result.stdout


def git(root: Path, *args: str, env: dict | None = None) -> str:
    return git_bytes(root, *args, env=env).decode("utf-8", "replace")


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
        code, path, old_path = entry[:2], entry[3:], None
        if "U" in code or code in {"AA", "DD"}:
            raise RepoError(f"unresolved merge conflict in {path}")
        if "R" in code or "C" in code:
            source = next(entries, None)  # the old path comes as its own entry
            status = "renamed" if "R" in code else "added"
            old_path = source if status == "renamed" else None
        elif "D" in code:
            status = "deleted"
        elif code == "??" or "A" in code:
            status = "added"
        else:
            status = "modified"
        changes.append(Change(status, path, old_path))
    return changes


def changed_files(root: Path) -> list[Change]:
    return parse_status(git(root, "status", "--porcelain", "-z", "--untracked-files=all"))


def parse_staged(output: str) -> dict[str, str]:
    """Parse `git diff --cached --raw -z` into {path: blob id}, regular files only."""
    fields = output.split("\0")
    staged = {}
    # Each entry is ":old_mode new_mode old_id new_id status", then the path.
    for info, path in zip(fields[::2], fields[1::2]):
        _, mode, _, blob, _ = info.split()
        if mode.startswith("100"):  # not a symlink or a submodule
            staged[path] = blob
    return staged


def staged_contents(
    root: Path, max_bytes: int, env: dict | None = None
) -> dict[str, bytes | None]:
    """Return the staged version of each file, or None if it is over max_bytes.

    Git stores a copy of a file at `git add`, so it can differ from the disk.
    """
    staged = parse_staged(git(
        root, "diff", "--cached", "--raw", "-z", "--no-abbrev", "--no-renames",
        "--diff-filter=d", env=env,
    ))
    if not staged:
        return {}
    # Two git calls in total, however many files are staged. Asking for the sizes
    # first means a huge file is never loaded into memory.
    blobs = sorted(set(staged.values()))
    listing = git_bytes(
        root, "cat-file", "--batch-check=%(objectsize)",
        stdin="".join(f"{blob}\n" for blob in blobs).encode(),
    ).decode().splitlines()
    if len(listing) != len(blobs) or not all(line.isdigit() for line in listing):
        raise RepoError("cannot read the staged files")
    sizes = {blob: int(size) for blob, size in zip(blobs, listing)}
    small = [blob for blob in blobs if sizes[blob] <= max_bytes]
    output = git_bytes(
        root, "cat-file", "--batch",
        stdin="".join(f"{blob}\n" for blob in small).encode(),
    )
    contents = {}
    position = 0
    for blob in small:
        # Each answer is a header line, the content, then one newline.
        start = output.index(b"\n", position) + 1
        contents[blob] = output[start:start + sizes[blob]]
        position = start + sizes[blob] + 1
    return {path: contents.get(blob) for path, blob in staged.items()}
