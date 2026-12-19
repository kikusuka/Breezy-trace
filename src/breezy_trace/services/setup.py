"""Guided first-run setup (``breezy-trace setup``).

Walks a new user through the four things that make Breezy Trace useful:
a registered project, an AI client wired to the MCP server, Git hooks for
automatic timeline entries, and a health check. Every step is skippable and
every prompt has a safe default; ``--yes`` runs the same steps with defaults
so the wizard also works in scripts.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

from breezy_trace.services import connect as connect_service
from breezy_trace.services.doctor import render, run_doctor
from breezy_trace.services.hooks import install_hooks
from breezy_trace.services.registry import ProjectRegistry, project_root_reason

Print = Callable[[str], None]
Prompt = Callable[[str], str]


def _ask(prompt_fn: Prompt, question: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    answer = prompt_fn(f"{question}{suffix}: ").strip()
    return answer or default


def _confirm(prompt_fn: Prompt, question: str, default: bool = True) -> bool:
    hint = "Y/n" if default else "y/N"
    answer = _ask(prompt_fn, f"{question} ({hint})", "y" if default else "n")
    return answer.lower() in ("y", "yes")


def _tty() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _step_project(
    registry: ProjectRegistry,
    *,
    assume_yes: bool,
    prompt_fn: Prompt,
    out: Print,
) -> object | None:
    """Return the project to set up, registering the current folder if needed."""
    project = registry.find_by_path(Path.cwd())
    if project is not None:
        out(f"  project: {project.name} ({project.path}) — already registered")
        return project
    try:
        root = registry.resolve_git_root(Path.cwd())
    except Exception:  # noqa: BLE001 - any failure means "not a usable repo"
        root = None
    if root is not None and project_root_reason(root) is None:
        if assume_yes or not _tty():
            do_it = assume_yes
        else:
            do_it = _confirm(prompt_fn, f"Register {root.name} as a project", default=True)
        if do_it:
            project = registry.register(root)
            out(f"  project: registered {project.name} ({project.path})")
            return project
        out("  project: skipped — run `breezy-trace register .` later")
        return None
    out("  project: this folder is not a registered Git project")
    out("    next: `breezy-trace new NAME` or `breezy-trace register PATH`")
    return None


def _step_connect(
    *,
    assume_yes: bool,
    clients: list[str] | None,
    allow_writes: bool,
    project_root: Path | None,
    prompt_fn: Prompt,
    out: Print,
) -> list[str]:
    """Wire detected AI clients; returns the client ids that were configured."""
    statuses = connect_service.list_clients()
    usable = [s for s in statuses if s.spec.kind == "claude-code" or s.installed]
    if not usable:
        out("  ai tools: none detected (Claude Desktop/Code, Cursor, Windsurf)")
        return []
    if clients:
        chosen = clients
    elif assume_yes or not _tty():
        chosen = [] if not assume_yes else [s.spec.id for s in usable[:1]]
    else:
        out("  ai tools found:")
        for index, status in enumerate(usable, start=1):
            mark = "already connected" if status.configured else status.spec.blurb
            out(f"    {index}. {status.spec.name} — {mark}")
        answer = _ask(prompt_fn, "Connect which? (number, 'all', or Enter to skip)", "")
        if not answer:
            return []
        if answer.lower() == "all":
            chosen = [s.spec.id for s in usable]
        elif answer.isdigit() and 1 <= int(answer) <= len(usable):
            chosen = [usable[int(answer) - 1].spec.id]
        else:
            out("  ai tools: skipped")
            return []
    done: list[str] = []
    for client_id in chosen:
        try:
            lines = connect_service.connect_client(
                client_id,
                allow_writes=allow_writes,
                project=project_root,
                scope="user",
            )
        except connect_service.ConnectError as error:
            out(f"  ai tools: {client_id} failed — {error}")
            continue
        for line in lines:
            out(f"  ai tools: {line}")
        done.append(client_id)
    if done:
        out("  ai tools: restart the app(s) to pick up Breezy Trace")
    return done


def _step_hooks(
    project,
    *,
    assume_yes: bool,
    prompt_fn: Prompt,
    out: Print,
) -> bool:
    """Offer to install Git hooks for automatic timeline entries."""
    if project is None or getattr(project, "is_remote", False):
        return False
    from breezy_trace.services.git import hooks_dir

    hooks_path = hooks_dir(Path(project.path))
    if hooks_path is None:
        out("  git hooks: could not locate the hooks directory")
        return False
    if assume_yes or not _tty():
        do_it = assume_yes
    else:
        do_it = _confirm(
            prompt_fn,
            "Install Git hooks so commits and merges land on the timeline",
            default=True,
        )
    if not do_it:
        out("  git hooks: skipped")
        return False
    results = install_hooks(hooks_path)
    installed = [name for name, state in results.items() if state == "installed"]
    if installed:
        out(f"  git hooks: installed {', '.join(installed)}")
    else:
        out("  git hooks: already installed")
    return True


def _step_doctor(out: Print) -> int:
    """Run the health check and report failures; returns the fail count."""
    checks = run_doctor()
    failures = sum(1 for check in checks if check.status == "fail")
    out("  health check:")
    for line in render(checks).splitlines():
        out(f"    {line}")
    return failures


def run_setup(
    *,
    assume_yes: bool = False,
    clients: list[str] | None = None,
    allow_writes: bool = False,
    prompt_fn: Prompt | None = None,
    out: Print | None = None,
) -> int:
    """Run the guided setup; returns a process exit code."""
    prompt_fn = prompt_fn or input
    out = out or print
    registry = ProjectRegistry()

    out("Breezy Trace setup")
    out("=" * 40)

    project = _step_project(registry, assume_yes=assume_yes, prompt_fn=prompt_fn, out=out)
    project_root = Path(project.path) if project is not None else Path.cwd()

    _step_connect(
        assume_yes=assume_yes,
        clients=clients,
        allow_writes=allow_writes,
        project_root=project_root,
        prompt_fn=prompt_fn,
        out=out,
    )
    _step_hooks(project, assume_yes=assume_yes, prompt_fn=prompt_fn, out=out)
    failures = _step_doctor(out)

    out("=" * 40)
    if failures:
        out(f"Done with {failures} health-check failure(s) — see `breezy-trace doctor`.")
        return 1
    out("Done. Open Breezy Trace with `breezy-trace`.")
    return 0
