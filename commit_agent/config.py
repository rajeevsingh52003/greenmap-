"""Read the list of repos and the expected email from a JSON file."""

import json
from dataclasses import dataclass
from pathlib import Path


class ConfigError(Exception):
    """The config file is missing or not usable."""


@dataclass(frozen=True)
class Config:
    repos: tuple[Path, ...] = ()
    email: str | None = None


def load(path: Path) -> Config:
    try:
        # utf-8-sig also accepts the hidden marker some Windows editors add.
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise ConfigError(f"cannot read {path}: {error.strerror}") from error
    except ValueError as error:
        raise ConfigError(f"{path} is not valid JSON: {error}") from error

    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    unknown = sorted(data.keys() - {"repos", "email"})
    if unknown:
        raise ConfigError(f"unknown setting in {path}: {', '.join(unknown)}")
    repos = data.get("repos", [])
    if not isinstance(repos, list) or not all(isinstance(r, str) and r for r in repos):
        raise ConfigError("'repos' must be a list of folder paths")
    email = data.get("email")
    if email is not None and (not isinstance(email, str) or not email.strip()):
        raise ConfigError("'email' must be a non-empty string")

    # Relative paths start at the config file, so it works from any folder.
    try:
        folders = tuple(path.parent / Path(repo).expanduser() for repo in repos)
    except RuntimeError as error:
        raise ConfigError(f"cannot find the home folder in 'repos': {error}") from error
    return Config(folders, email.strip() if email else None)
