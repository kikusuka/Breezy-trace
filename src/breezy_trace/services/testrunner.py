"""Run a project's detected test suite and record the outcome.

V1 supports pytest only: it is the runner ``detect_commands`` already
recognises for Python projects, and its ``--junitxml`` report gives exact
counts without scraping console output. Other ecosystems are detected but not
executed — the CLI says so honestly instead of guessing.
"""

from __future__ import annotations

import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from breezy_trace.core.models import Project
from breezy_trace.services.runners import detect_commands, resolve_executable
from breezy_trace.services.testruns import TestRunStore

DEFAULT_TIMEOUT_SECONDS = 600
_OUTPUT_TAIL_LINES = 40


def find_test_command(root: Path):
    """The detected pytest ``RunCommand`` for ``root``, or ``None``."""
    return next(
        (command for command in detect_commands(root) if command.label == "pytest"),
        None,
    )


def run_project_tests(
    db_path: Path,
    project: Project,
    extra_args: tuple[str, ...] = (),
    *,
    source: str = "human:cli",
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run pytest in the project root, record the run, return the summary."""
    root = Path(project.path)
    command = find_test_command(root)
    if command is None:
        raise ValueError(
            "No pytest project detected (needs pyproject.toml, pytest.ini, "
            "tests/ or setup.cfg). Only pytest is supported for now."
        )
    argv = resolve_executable(command, root=root)
    if argv is None:
        raise ValueError("`python -m pytest` is not available on PATH.")

    display = " ".join(command.args)
    if extra_args:
        display = f"{display} {' '.join(extra_args)}"

    started = time.monotonic()
    timed_out = False
    with tempfile.TemporaryDirectory(prefix="breezy-trace-test-") as tmp:
        junit = Path(tmp) / "junit.xml"
        full_argv = [*argv, "-q", f"--junitxml={junit}", *extra_args]
        try:
            process = subprocess.run(
                full_argv,
                cwd=root,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            exit_code = process.returncode
            output = (process.stdout or "") + (process.stderr or "")
        except subprocess.TimeoutExpired as error:
            timed_out = True
            exit_code = -1
            out = error.stdout or ""
            err = error.stderr or ""
            output = (out if isinstance(out, str) else out.decode("utf-8", "replace")) + (
                err if isinstance(err, str) else err.decode("utf-8", "replace")
            )
        duration = time.monotonic() - started
        counts = junit_counts(junit) if not timed_out else None

    run_id = TestRunStore(db_path).record(
        project,
        command=display,
        exit_code=exit_code,
        **(counts or {}),
        duration_seconds=round(duration, 3),
        source=source,
    )
    return {
        "run_id": run_id,
        "command": display,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_seconds": round(duration, 3),
        **(counts or {}),
        "output_tail": "\n".join(output.splitlines()[-_OUTPUT_TAIL_LINES:]),
    }


def junit_counts(path: Path) -> dict[str, int] | None:
    """``{passed, failed, skipped, errors}`` from a JUnit XML report, or None."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    if not suites:
        return None
    tests = failures = errors = skipped = 0
    for suite in suites:
        tests += int(suite.get("tests", 0))
        failures += int(suite.get("failures", 0))
        errors += int(suite.get("errors", 0))
        skipped += int(suite.get("skipped", 0))
    return {
        "passed": max(tests - failures - errors - skipped, 0),
        "failed": failures,
        "skipped": skipped,
        "errors": errors,
    }
