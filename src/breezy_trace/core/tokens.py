"""Token estimation — the single swappable estimator (ADR-015).

``ceil(characters / 4)`` is deliberately crude: it is an estimate, always
labelled as such, and every consumer goes through this one function so a
real tokenizer can replace it later without touching callers.
"""


def estimate_tokens(text: str) -> int:
    """Estimated tokens for ``text``: ``ceil(len(text) / 4)``."""
    return (len(text) + 3) // 4


def estimate_file_tokens(size_bytes: int) -> int:
    """Estimated tokens for a whole file of ``size_bytes`` bytes."""
    return (size_bytes + 3) // 4 if size_bytes > 0 else 0
