"""Opt-in Git hook management (ADR-007).

Hook scripts are POSIX ``sh`` — every Git for Windows, macOS and Linux
installation runs hooks through ``sh``. They invoke
``"<python>" -m breezy_trace hook <name>``, discard all output and always
exit 0, so Breezy Trace can never block or fail a Git operation. Only
files carrying :data:`MARKER` are ever removed.
"""

import os
import sys
from contextlib import suppress
from pathlib import Path

MARKER = "# Breezy Trace hook — installed by `breezy-trace hooks install`."

# hook file name -> the ``hook`` subcommand argument it reports.
MANAGED_HOOKS = ("post-commit", "post-merge")


def hook_script(python: str, hook: str) -> str:
    """Render the POSIX sh body for one managed hook."""
    return (
        "#!/bin/sh\n"
        f"{MARKER}\n"
        f'"{python}" -m breezy_trace hook {hook} >/dev/null 2>&1 || true\n'
        "exit 0\n"
    )


def _hook_path(hooks: Path, hook: str) -> Path:
    return hooks / hook


def _is_ours(path: Path) -> bool:
    try:
        return MARKER in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def hook_status(hooks: Path, hook: str) -> str:
    """``missing``, ``ours`` or ``foreign`` for one hook file."""
    path = _hook_path(hooks, hook)
    if not path.exists():
        return "missing"
    return "ours" if _is_ours(path) else "foreign"


def install_hooks(
    hooks: Path, python: str | None = None, *, hooks_to_install=MANAGED_HOOKS
) -> dict[str, str]:
    """Write managed hook scripts; foreign hooks are reported, never touched.

    Returns ``{hook: "installed" | "already" | "foreign"}``.
    """
    python = python or Path(sys.executable).as_posix()
    hooks.mkdir(parents=True, exist_ok=True)
    results: dict[str, str] = {}
    for hook in hooks_to_install:
        path = _hook_path(hooks, hook)
        if path.exists():
            results[hook] = "already" if _is_ours(path) else "foreign"
            continue
        path.write_text(hook_script(python, hook), encoding="utf-8", newline="\n")
        # Windows does not need the exec bit; Git for Windows runs sh anyway.
        with suppress(OSError):
            os.chmod(path, 0o755)
        results[hook] = "installed"
    return results


def uninstall_hooks(hooks: Path, *, hooks_to_remove=MANAGED_HOOKS) -> list[str]:
    """Delete only Breezy Trace-managed hook files; returns names removed."""
    removed: list[str] = []
    for hook in hooks_to_remove:
        path = _hook_path(hooks, hook)
        if path.exists() and _is_ours(path):
            path.unlink()
            removed.append(hook)
    return removed
