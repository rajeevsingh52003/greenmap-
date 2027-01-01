"""Run a project's tests. This runs the project's own code, so it is opt-in."""

import os
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .detect import Command

TIMEOUT = 600  # seconds allowed for each command

PASSED = "passed"
FAILED = "failed"
NO_TESTS = "no tests ran"
TIMED_OUT = "timed out"
NOT_STARTED = "could not start"

# pytest, and unittest from Python 3.12, exit with 5 when they find no tests.
NO_TESTS_EXIT_CODE = 5


@dataclass(frozen=True)
class TestResult:
    command: Command
    status: str
    seconds: float = 0.0
    exit_code: int | None = None  # None if it timed out or never started

    @property
    def ok(self) -> bool:
        return self.status in (PASSED, NO_TESTS)


def find_program(root: Path, name: str) -> str | None:
    """Return the full path of the program to run, or None if it is missing."""
    if name.startswith("."):  # a wrapper inside the project, such as ./gradlew
        path = root.resolve() / name
        return str(path) if path.is_file() else None
    # Windows needs the full name here, because npm is really npm.cmd.
    return shutil.which(name)


def stop(process: subprocess.Popen) -> None:
    """Stop the command and everything it started, such as npm's node process."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass  # it finished by itself
    process.kill()
    process.wait()


def status_of(command: Command, exit_code: int) -> str:
    if exit_code == 0:
        return PASSED
    if command[0] == "python" and exit_code == NO_TESTS_EXIT_CODE:
        return NO_TESTS
    return FAILED


def run_tests(root: Path, command: Command, timeout: float = TIMEOUT) -> TestResult:
    """Run one test command in the project folder and wait for its result.

    The output is thrown away, because test logs can contain secrets.
    """
    program = find_program(root, command[0])
    if program is None:
        return TestResult(command, NOT_STARTED)
    start = time.monotonic()
    try:
        process = subprocess.Popen(
            [program, *command[1:]],
            cwd=root,
            # Many Node tools wait for file changes forever unless CI is set.
            env={"CI": "true", **os.environ},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",  # lets stop() reach child processes
        )
    except OSError:
        return TestResult(command, NOT_STARTED)
    try:
        exit_code = process.wait(timeout)
    except subprocess.TimeoutExpired:
        stop(process)
        return TestResult(command, TIMED_OUT, time.monotonic() - start)
    except BaseException:  # Ctrl+C: don't leave the tests running
        stop(process)
        raise
    seconds = time.monotonic() - start
    return TestResult(command, status_of(command, exit_code), seconds, exit_code)
