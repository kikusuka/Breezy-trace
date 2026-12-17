"""Command-line entry point."""

from __future__ import annotations

import sys


def _run_tui(*args, **kwargs):
    """Compatibility hook: tests patch this on the package entry point."""
    from breezy_trace.cli._main import _run_tui as real_run_tui

    return real_run_tui(*args, **kwargs)


def ProjectRegistry(*args, **kwargs):
    """Compatibility hook: tests patch this on the package entry point."""
    from breezy_trace.services.registry import ProjectRegistry as RealProjectRegistry

    return RealProjectRegistry(*args, **kwargs)


def _prompt_main(argv: list[str]) -> int:
    """Fast path for `breezy-trace prompt` (no TUI/Rich/Textual imports)."""
    import argparse
    import os
    import sqlite3
    from pathlib import Path

    from breezy_trace.cli.output import _stdout_text
    from breezy_trace.cli.prompt import SHELLS, SNIPPETS, prompt_segment
    from breezy_trace.ui.theme.glyphs import glyph_mode

    parser = argparse.ArgumentParser(prog="breezy-trace", add_help=True)
    parser.add_argument("--fast", action="store_true")
    parser.add_argument("--unicode", action="store_true")
    parser.add_argument("--init", choices=SHELLS)
    args = parser.parse_args(argv)
    if args.init:
        print(SNIPPETS[args.init], end="")
        return 0
    ascii_only = not args.unicode or glyph_mode() != "full"
    try:
        data_dir = os.environ.get("BREEZY_TRACE_DATA_DIR")
        if data_dir:
            db_path = Path(data_dir).expanduser() / "trace.sqlite3"
        else:
            from platformdirs import user_data_path

            db_path = user_data_path("breezy-trace", "Breezy Labs") / "trace.sqlite3"

        # Minimal registry-like object for prompt (avoid importing full services stack).
        class _R:
            pass

        reg = _R()
        reg.db_path = db_path

        def _list_projects():
            if not db_path.exists():
                return []
            conn = sqlite3.connect(str(db_path))
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    "SELECT id, name, path, created_at, remote_url, is_remote FROM projects"
                ).fetchall()
            except (sqlite3.Error, OSError):
                return []
            finally:
                conn.close()
            from types import SimpleNamespace

            return [SimpleNamespace(**dict(row)) for row in rows]

        def _find_by_path(cwd: Path):
            from breezy_trace.services.registry import ProjectRegistry

            # Fallback to real resolver when needed (handles git-root matching).
            return ProjectRegistry(db_path).find_by_path(cwd)

        reg.list_projects = _list_projects
        reg.find_by_path = _find_by_path

        segment = prompt_segment(reg, Path.cwd(), ascii_only=ascii_only, fast=args.fast)
    except Exception:  # noqa: BLE001 - a prompt must never print a traceback
        return 0
    if segment:
        _stdout_text(segment)
    return 0


def main() -> None:
    argv = sys.argv[1:]
    # Fast path: prompt must be quick and never load the TUI.
    args = list(argv)
    if args and args[0] == "prompt":
        raise SystemExit(_prompt_main(args[1:]))
    if len(args) >= 2 and args[0] == "--no-intro" and args[1] == "prompt":
        raise SystemExit(_prompt_main(args[2:]))

    from breezy_trace.cli._main import main as _main

    _main(argv)


def __getattr__(name: str):
    # Keep old imports like `from breezy_trace.cli import build_parser` working.
    import importlib

    mod = importlib.import_module("breezy_trace.cli._main")
    return getattr(mod, name)
