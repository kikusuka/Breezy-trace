"""Secret detection and redaction for journal text (M21).

Two jobs, deliberately conservative:

- :func:`find_secrets` names the *kinds* of credential-looking material in a
  text so writers (CLI, TUI) can warn once without ever echoing the secret.
- :func:`redact_secrets` rewrites those spans as ``[redacted]`` so exports
  (the Markdown handoff) can leave the machine safely.

Patterns favour precision over recall: a private-key header, well-known
token prefixes (AWS, GitHub, Slack, JWT), credentials inside URLs, and
``key = value`` assignments with token-shaped values. Prose like "the token
expired" does not match because a value must follow ``:``/``=``.
"""

import re

_TOKENISH = r"[A-Za-z0-9+/=_-]{12,}"

# (kind, pattern, replacement-template-or-None-for-whole-match)
_PATTERNS: tuple[tuple[str, re.Pattern[str], str | None], ...] = (
    (
        "private-key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[A-Za-z0-9+/=\s]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
        None,
    ),
    ("private-key-header", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), None),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), None),
    (
        "github-token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
        None,
    ),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), None),
    (
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        None,
    ),
    (
        "url-credentials",
        re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^\s/:@]+:)[^\s/@]+(@)"),
        r"\1[redacted]\2",
    ),
    (
        "assigned-secret",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|password|passwd|pwd)\b"
            rf"\s*[:=]\s*[\"']?({_TOKENISH})"
        ),
        None,  # handled specially: keep the key name, redact the value
    ),
)


def find_secrets(text: str) -> list[str]:
    """Sorted unique kinds of credential-looking material in ``text``.

    Never returns the matched text itself — callers may show the kinds in a
    warning without leaking the secret.
    """
    kinds = {kind for kind, pattern, _ in _PATTERNS if pattern.search(text)}
    return sorted(kinds)


def redact_secrets(text: str) -> str:
    """Return ``text`` with every detected secret span replaced by ``[redacted]``."""
    redacted = text
    for kind, pattern, template in _PATTERNS:
        if template is not None:
            redacted = pattern.sub(template, redacted)
        elif kind == "assigned-secret":
            # Keep ``name =`` visible; blank only the value.
            redacted = pattern.sub(
                lambda m: m.group(0)[: m.start(1) - m.start(0)] + "[redacted]", redacted
            )
        else:
            redacted = pattern.sub("[redacted]", redacted)
    return redacted
