"""The feature catalogue behind the "Browse all features" screen.

Every capability Breezy Trace has — including the ones with no key — is
described once here, grouped for humans. ``ui.keymap`` covers keyed actions;
this catalogue covers the rest: CLI-only tools, agent surfaces and settings.
Like the keymap it holds user-facing words, so renderers never invent copy.
"""

from dataclasses import dataclass

from rich.text import Text

from breezy_trace.ui.theme import PALETTE


@dataclass(frozen=True, slots=True)
class FeatureItem:
    """One capability: what it does and how to reach it."""

    name: str
    blurb: str
    how: str  # a key, a palette path or a CLI command


@dataclass(frozen=True, slots=True)
class FeatureGroup:
    """A titled cluster of related features."""

    title: str
    items: tuple[FeatureItem, ...]


FEATURES: tuple[FeatureGroup, ...] = (
    FeatureGroup(
        "Every day",
        (
            FeatureItem(
                "Resume",
                "Where you left off, what is next and why, in ten seconds.",
                "open a project · 1",
            ),
            FeatureItem("Notes", "Write down what happened or what comes next.", "n"),
            FeatureItem(
                "Tasks",
                "Track work with priority and due dates; complete or reopen.",
                "t · x done · X reopen",
            ),
            FeatureItem(
                "Decisions",
                "Record what was decided and why; supersede when it changes.",
                "d · D supersede",
            ),
            FeatureItem(
                "Focus sessions",
                "Mark a stretch of heads-down work on the timeline.",
                "f",
            ),
            FeatureItem(
                "Search",
                "Full-text search across notes, tasks and decisions.",
                "/ · breezy-trace search QUERY",
            ),
            FeatureItem(
                "Standup & review",
                "Daily standup and a weekly retrospective per project.",
                ": → Standup / Weekly review",
            ),
        ),
    ),
    FeatureGroup(
        "See your project",
        (
            FeatureItem("Metrics", "Commits, streaks, rhythm, churn and hot files.", "2"),
            FeatureItem("Git tab", "Branch graph, remotes and working-tree state.", "4"),
            FeatureItem(
                "Activity",
                "File-activity snapshots and AI coding-session discovery.",
                "5 · a scan · s sync sessions",
            ),
            FeatureItem(
                "Code intelligence",
                "Map symbols and imports; search code, find callers and impact.",
                "6 · i index · breezy-trace code …",
            ),
            FeatureItem(
                "TODO import",
                "Turn TODO/FIXME comments into tasks without duplicates.",
                "m (Metrics tab)",
            ),
            FeatureItem(
                "Run commands",
                "Run the project's own detected test/build commands.",
                "R (Resume tab)",
            ),
        ),
    ),
    FeatureGroup(
        "Hand off to an AI assistant",
        (
            FeatureItem(
                "Handoff brief",
                "A Markdown 'where you left off' brief for any agent or teammate.",
                "e · breezy-trace handoff",
            ),
            FeatureItem(
                "Context file",
                "A safe-to-commit 'how to work here' doc for coding agents.",
                ": → Export an agent context file",
            ),
            FeatureItem(
                "Connect an AI tool",
                "One command wires Claude, Cursor, Windsurf or OpenCode to your project memory.",
                ": → Connect an AI assistant · breezy-trace connect",
            ),
            FeatureItem(
                "MCP server",
                "The local server AI tools talk to (started by `connect` or by hand).",
                "breezy-trace mcp · docs/MCP.md",
            ),
            FeatureItem(
                "AI session discovery",
                "See which Claude Code / OpenCode sessions happened here — metadata only.",
                "s (Activity tab)",
            ),
        ),
    ),
    FeatureGroup(
        "Protect your data",
        (
            FeatureItem(
                "Backup",
                "A portable copy of everything Breezy Trace knows.",
                "b · breezy-trace backup",
            ),
            FeatureItem(
                "Git hooks",
                "Auto-log commits and merges on the timeline (opt-in, never blocks Git).",
                ": → Install Git hooks",
            ),
            FeatureItem(
                "Health check",
                "Verifies the install, database, Git and the agent connection.",
                "breezy-trace doctor · : → Run a health check",
            ),
            FeatureItem(
                "Secret guard",
                "Credential-looking text is flagged on write and redacted on export.",
                "automatic",
            ),
            FeatureItem(
                "Settings",
                "Theme, motion, exit note and every preference, validated.",
                "7 · breezy-trace config",
            ),
        ),
    ),
    FeatureGroup(
        "From the shell",
        (
            FeatureItem(
                "Inspect",
                "status · inspect · branches · resume without opening the app.",
                "breezy-trace status",
            ),
            FeatureItem(
                "Journal CLI",
                "notes, tasks, decisions and the timeline from any shell.",
                "breezy-trace journal · tasks · decisions",
            ),
            FeatureItem(
                "Machine output",
                "Stable --json and --plain output for scripts.",
                "add --json or --plain to most commands",
            ),
            FeatureItem(
                "Demo",
                "A packaged example project with a week of realistic data.",
                "breezy-trace demo",
            ),
            FeatureItem(
                "Setup wizard",
                "Guided first run: project, AI tool, Git hooks and a health check.",
                "breezy-trace setup",
            ),
            FeatureItem(
                "Explorer menu",
                "Right-click any folder to open or register it.",
                "breezy-trace integrate install",
            ),
            FeatureItem(
                "Shell prompt",
                "Branch and dirty-state in your prompt.",
                "breezy-trace prompt --init",
            ),
        ),
    ),
)


def build_features_text() -> Text:
    """Render the catalogue as a scrollable help-style document."""
    out = Text()
    for group in FEATURES:
        out.append(f"\n{group.title.upper()}\n", style=f"bold {PALETTE['primary']}")
        name_width = max(len(item.name) for item in group.items)
        for item in group.items:
            out.append(f"{item.name:<{name_width}}  ", style=f"bold {PALETTE['text']}")
            out.append(f"{item.blurb}\n", style=PALETTE["muted"])
            out.append(f"{'':<{name_width}}  {item.how}\n", style=PALETTE["ice"])
    return out
