"""Activity tab: file-activity snapshots plus discovered agent sessions."""

from breezy_trace.core.models import Project
from breezy_trace.core.time import format_when
from breezy_trace.services.activity import FileActivityStore
from breezy_trace.services.agents import AgentSessionStore


class ActivityView:
    """The activity workspace (``_activity``, ``_agents``, ``_activity_view``)."""

    def _agents(self, project: Project) -> str:
        sessions = AgentSessionStore(self.registry.db_path).list_sessions(project, limit=20)
        lines = [
            "AGENT SESSIONS",
            "Metadata only. Breezy Trace does not read prompts or transcripts.",
            "",
        ]
        for item in sessions:
            stamp = item["ended_at"] or item["started_at"]
            when = format_when(stamp, self._now()) if stamp else "time unavailable"
            lines.append(f"{item['provider']}  ·  {when}")
            lines.append(f"  Session: {item['external_id']}")
            metadata = item["metadata"]
            if metadata:
                lines.append(f"  Metadata: {metadata}")
        if not sessions:
            lines.append("No sessions indexed yet.")
            lines.append("Run: breezy-trace sessions --sync")
        return "\n".join(lines)

    def _activity(self, project: Project) -> str:
        events = FileActivityStore(self.registry.db_path).list_events(project, limit=40)
        lines = [
            "FILE ACTIVITY",
            "Recorded Git path/status transitions only. File contents are never stored.",
            "",
        ]
        for item in events:
            lines.append(f"{format_when(item['observed_at'], self._now())}  {item['event_type']}")
            lines.append(f"  {item['path']}")
            lines.append(f"  Evidence: {item['evidence']}")
        if not events:
            lines.extend(["No activity snapshots recorded.", "Run: breezy-trace activity scan"])
        lines.extend(
            [
                "",
                "Keys: a scan the working tree now · s sync agent sessions",
                "Scanning is explicit; no background watcher is running.",
            ]
        )
        return "\n".join(lines)

    def _activity_view(self, project: Project) -> str:
        """File activity and agent sessions share one screen."""
        return self._activity(project) + "\n\n" + self._agents(project)
