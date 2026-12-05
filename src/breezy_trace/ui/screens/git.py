"""Git tab: branch intelligence plus the local branch graph."""

from pathlib import Path

from rich.console import RenderableType

from breezy_trace.core.models import Project
from breezy_trace.services.git import branch_intelligence, inspect_status
from breezy_trace.ui.text import _colorize
from breezy_trace.ui.theme.glyphs import glyph


class GitView:
    """The git workspace (``_git``)."""

    def _git(self, project: Project) -> RenderableType:
        data = branch_intelligence(Path(project.path))
        status = inspect_status(Path(project.path))
        if not data.get("available", True):
            return "GIT INTELLIGENCE · READ ONLY\n\nGit is unavailable or the inspection timed out."
        lines = [
            "GIT INTELLIGENCE · READ ONLY",
            f"Current branch: {status.branch}",
            f"Upstream: {data['upstream'] or 'not configured'}",
            (
                f"Ahead: {data['ahead'] if data['ahead'] is not None else 'unknown'} | "
                f"Behind: {data['behind'] if data['behind'] is not None else 'unknown'}"
            ),
            "Remote branch data is cached locally; no fetch is performed.",
            "",
            f"LOCAL BRANCHES ({len(data['local_branches'])})",
        ]
        lines.extend(
            f"{glyph('bullet')} {item['name']}  {item['sha']}" for item in data["local_branches"]
        )
        lines.extend(["", f"CACHED REMOTE BRANCHES ({len(data['remote_branches'])})"])
        lines.extend(
            f"{glyph('bullet')} {item['name']}  {item['sha']}" for item in data["remote_branches"]
        )
        lines.extend(["", f"UNPUSHED COMMITS ({len(data['unpushed_commits'])})"])
        lines.extend(
            f"{glyph('bullet')} {item['sha']}  {item['subject']}"
            for item in data["unpushed_commits"]
        )
        lines.extend(["", f"UPSTREAM-ONLY COMMITS ({len(data['upstream_only_commits'])})"])
        lines.extend(
            f"{glyph('bullet')} {item['sha']}  {item['subject']}"
            for item in data["upstream_only_commits"]
        )
        lines.extend(["", f"STASHES ({len(data['stashes'])})"])
        lines.extend(
            f"{glyph('bullet')} {item['ref']}  {item['subject']}" for item in data["stashes"]
        )
        text = _colorize("\n".join(lines))
        text.append("\n")
        self._append_graph(text, Path(project.path))
        return text
