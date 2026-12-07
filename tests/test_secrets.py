"""Secret guard and export redaction (M21)."""

import subprocess
from pathlib import Path

from breezy_trace.services.actions import build_handoff
from breezy_trace.services.journal import JournalStore
from breezy_trace.services.registry import ProjectRegistry
from breezy_trace.services.secrets import find_secrets, redact_secrets

AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
GITHUB_TOKEN = "ghp_" + "a" * 36
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"


def test_find_secrets_names_kinds_without_the_secret() -> None:
    text = f"deploy with {AWS_KEY} and token {GITHUB_TOKEN}"
    kinds = find_secrets(text)
    assert kinds == ["aws-access-key", "github-token"]
    assert AWS_KEY not in " ".join(kinds)


def test_find_secrets_ignores_prose_and_short_values() -> None:
    assert find_secrets("the token expired yesterday; password: hunter2") == []
    assert find_secrets("api_key=short") == []
    assert find_secrets("") == []


def test_find_secrets_covers_url_and_assigned_and_jwt() -> None:
    text = (
        "see https://user:s3cr3tpassw0rd@example.com/x "
        "api_key=abcdef1234567890jwt "
        f"auth: {JWT}"
    )
    kinds = find_secrets(text)
    assert "url-credentials" in kinds
    assert "assigned-secret" in kinds
    assert "jwt" in kinds


def test_find_secrets_private_key_block_and_header() -> None:
    block = "-----BEGIN RSA PRIVATE KEY-----\nMIIBOg==\n-----END RSA PRIVATE KEY-----"
    assert "private-key" in find_secrets(f"key:\n{block}")
    assert "private-key-header" in find_secrets("oops -----BEGIN OPENSSH PRIVATE KEY-----")


def test_redact_secrets_removes_every_kind() -> None:
    text = (
        f"{AWS_KEY} {GITHUB_TOKEN} {JWT} "
        "https://user:s3cr3tpassw0rd@example.com "
        "api_key=abcdef1234567890jwt"
    )
    out = redact_secrets(text)
    for secret in (AWS_KEY, GITHUB_TOKEN, JWT, "s3cr3tpassw0rd", "abcdef1234567890jwt"):
        assert secret not in out
    assert "[redacted]" in out
    # URL keeps scheme/user/host shape; assignment keeps the key name.
    assert "https://user:[redacted]@example.com" in out
    assert "api_key=[redacted]" in out


def test_redact_secrets_is_idempotent_and_safe_on_clean_text() -> None:
    clean = "nothing to see here, just prose about tokens and passwords"
    assert redact_secrets(clean) == clean
    once = redact_secrets(f"key is {AWS_KEY}")
    assert redact_secrets(once) == once


def _project(tmp_path: Path):
    db = tmp_path / "data"
    db.mkdir(exist_ok=True)
    registry = ProjectRegistry(db_path=db / "trace.sqlite3")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    project = registry.register(repo)
    return project, JournalStore(registry.db_path)


def test_handoff_redacts_secrets_and_says_so(tmp_path: Path) -> None:
    project, store = _project(tmp_path)
    store.add_note(project, "deploy notes", body=f"aws key {AWS_KEY} live")

    text = build_handoff(store.db_path, project)

    assert AWS_KEY not in text
    assert "[redacted]" in text
    assert "redacted before export" in text
