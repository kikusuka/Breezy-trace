"""Local project registration and lookup."""

import os
import sqlite3
import subprocess
import uuid
from contextlib import closing
from pathlib import Path

from breezy_trace.core.config import database_path
from breezy_trace.core.database import connect
from breezy_trace.core.models import Project
from breezy_trace.core.time import iso_utc, utc_now
from breezy_trace.services.remotes import parse_remote_url


class ProjectError(ValueError):
    """Raised when a project cannot be registered or resolved."""


def project_root_reason(path: Path) -> str | None:
    """Explain why ``path`` cannot be a project root, or return None when it can.

    The home folder, every folder above it, and filesystem or drive roots are
    never projects. A Git repository rooted there would otherwise capture every
    folder below it, including real projects.
    """
    resolved = path.expanduser().resolve()
    home = Path.home().expanduser().resolve()
    if resolved == home:
        return "your home folder"
    if resolved == Path(resolved.anchor).resolve():
        return "a drive root" if resolved.drive else "a filesystem root"
    try:
        home.relative_to(resolved)
    except ValueError:
        return None
    return "a parent of your home folder"


class ProjectRegistry:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or database_path()

    def _connect(self) -> sqlite3.Connection:
        return connect(self.db_path)

    @staticmethod
    def resolve_git_root(path: Path) -> Path:
        candidate = path.expanduser().resolve()
        if not candidate.exists():
            raise ProjectError(f"Path does not exist: {candidate}")
        try:
            # Ignore inherited repository overrides. A parent shell or IDE may
            # export GIT_DIR/GIT_WORK_TREE, making an unrelated folder appear
            # to belong to that repository.
            env = {
                key: value
                for key, value in os.environ.items()
                if not key.upper().startswith("GIT_")
            }
            result = subprocess.run(
                ["git", "-C", str(candidate), "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                check=False,
                timeout=12,
                env=env,
            )
        except FileNotFoundError as error:
            raise ProjectError("Git is not installed or is not available on PATH.") from error
        except subprocess.TimeoutExpired as error:
            raise ProjectError("Git repository discovery timed out.") from error
        if result.returncode != 0:
            raise ProjectError(f"Not inside a Git repository: {candidate}")
        return Path(result.stdout.strip()).resolve()

    def register(self, path: Path, name: str | None = None) -> Project:
        candidate = path.expanduser().resolve()
        root = self.resolve_git_root(candidate)
        reason = project_root_reason(root)
        if reason is not None:
            # A broad accidental repository (for example, a home directory) must
            # never be registered. Its ordinary child folders can still become
            # their own Git repositories, so let callers offer that safe action.
            if project_root_reason(candidate) is None:
                raise ProjectError(f"Not inside a Git repository: {candidate}")
            raise ProjectError(
                f"This is {reason}, not a project. Register the project folder inside it instead."
            )
        now = iso_utc(utc_now())
        project = Project(
            id=str(uuid.uuid4()),
            name=(name or root.name).strip(),
            path=str(root),
            registered_at=now,
        )
        if not project.name:
            raise ProjectError("Project name cannot be empty.")
        try:
            with closing(self._connect()) as connection, connection:
                connection.execute(
                    """
                    INSERT INTO projects (id, name, path, registered_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (project.id, project.name, project.path, project.registered_at),
                )
        except sqlite3.IntegrityError as error:
            raise ProjectError(f"This project is already registered: {root}") from error
        return project

    def register_remote(self, url: str, name: str | None = None) -> Project:
        """Register a remote-only project: identity metadata, no local clone (ADR-010).

        ``url`` must parse as a remote (http(s) or scp-like SSH) via
        ``services.remotes.parse_remote_url``; local paths are refused. Nothing
        is fetched — the URL is stored, never contacted.
        """
        raw = url.strip()
        remote = parse_remote_url("origin", raw)
        if remote is None:
            raise ProjectError(
                f"Not a recognized remote URL: {url}. "
                "Expected something like https://github.com/owner/repo.git "
                "or git@github.com:owner/repo.git"
            )
        slug_name = remote.slug.rsplit("/", 1)[-1] or remote.host
        project = Project(
            id=str(uuid.uuid4()),
            name=(name or slug_name).strip(),
            path=raw,
            registered_at=iso_utc(utc_now()),
            remote_url=raw,
        )
        if not project.name:
            raise ProjectError("Project name cannot be empty.")
        try:
            with closing(self._connect()) as connection, connection:
                connection.execute(
                    """
                    INSERT INTO projects (id, name, path, registered_at, remote_url)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        project.id,
                        project.name,
                        project.path,
                        project.registered_at,
                        project.remote_url,
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise ProjectError(f"This project is already registered: {raw}") from error
        return project

    def unregister(self, name_or_path: str) -> bool:
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                "DELETE FROM projects WHERE name = ? OR path = ? OR path = ?",
                (
                    name_or_path,
                    name_or_path,
                    str(Path(name_or_path).expanduser().resolve()),
                ),
            )
            return cursor.rowcount > 0

    def list_projects(self) -> list[Project]:
        with closing(self._connect()) as connection, connection:
            rows = connection.execute(
                """
                SELECT id, name, path, registered_at, last_opened_at, remote_url
                FROM projects ORDER BY COALESCE(last_opened_at, registered_at) DESC
                """
            ).fetchall()
        return [Project(**dict(row)) for row in rows]

    def find_by_path(self, path: Path) -> Project | None:
        try:
            root = self.resolve_git_root(path)
        except ProjectError:
            return None
        if project_root_reason(root) is not None:
            return None
        with closing(self._connect()) as connection, connection:
            row = connection.execute(
                """
                SELECT id, name, path, registered_at, last_opened_at, remote_url
                FROM projects WHERE path = ?
                """,
                (str(root),),
            ).fetchone()
        return Project(**dict(row)) if row else None

    def mark_opened(self, project_id: str) -> None:
        now = iso_utc(utc_now())
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "UPDATE projects SET last_opened_at = ? WHERE id = ?",
                (now, project_id),
            )
