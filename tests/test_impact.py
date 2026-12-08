"""Impact queries: blast radius over the code index."""

import json
import subprocess
import sys
from pathlib import Path

from breezy_trace import cli
from breezy_trace.services.code_index import PythonCodeIndex
from breezy_trace.services.impact import CodeImpact
from breezy_trace.services.registry import ProjectRegistry


def make_project(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(root), "config", "user.name", "Trace Test"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(root), "config", "user.email", "trace@example.invalid"],
        check=True,
        capture_output=True,
    )
    db_path = tmp_path / "trace.sqlite3"
    project = ProjectRegistry(db_path).register(root)
    return root, project, db_path


def write_package(root: Path) -> None:
    package = root / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "b.py").write_text(
        "def helper(value):\n    return value * 2\n\n\nclass Thing:\n    pass\n",
        encoding="utf-8",
    )
    (package / "a.py").write_text(
        "import pkg.b\n\n\ndef use_it():\n    return pkg.b.helper(21)\n",
        encoding="utf-8",
    )
    (root / "app.py").write_text(
        "from pkg.b import helper\n\n\nresult = helper(1)\n",
        encoding="utf-8",
    )


def indexed_project(tmp_path: Path):
    root, project, db_path = make_project(tmp_path)
    write_package(root)
    PythonCodeIndex(db_path).index(project)
    return root, project, db_path


def test_file_impact_reports_importers_and_contents(tmp_path: Path) -> None:
    _root, project, db_path = indexed_project(tmp_path)

    report = CodeImpact(db_path).impact(project, "pkg/b.py")

    assert len(report["files"]) == 1
    target = report["files"][0]
    assert target["path"] == "pkg/b.py"
    assert target["language"] == "python"
    names = {symbol["qualified_name"] for symbol in target["symbols"]}
    assert {"helper", "Thing"} <= names
    depended = {edge["path"] for edge in target["depended_on_by"]}
    assert depended == {"pkg/a.py", "app.py"}
    modules = {edge["module"] for edge in target["depended_on_by"]}
    assert "pkg.b" in modules


def test_file_impact_lists_what_the_file_imports(tmp_path: Path) -> None:
    _root, project, db_path = indexed_project(tmp_path)

    report = CodeImpact(db_path).impact(project, "pkg/a.py")

    target = report["files"][0]
    assert target["path"] == "pkg/a.py"
    assert [edge["module"] for edge in target["imports"]] == ["pkg.b"]
    # Nothing imports pkg.a, so the blast radius inward is empty.
    assert target["depended_on_by"] == []


def test_symbol_impact_reports_call_sites(tmp_path: Path) -> None:
    _root, project, db_path = indexed_project(tmp_path)

    report = CodeImpact(db_path).impact(project, "helper")

    symbols = {symbol["qualified_name"]: symbol for symbol in report["symbols"]}
    assert "helper" in symbols
    sites = {(site["path"], site["caller"]) for site in symbols["helper"]["call_sites"]}
    # app.py calls helper() at module level; pkg/a.py calls pkg.b.helper(...).
    assert ("app.py", "<module>") in sites
    assert any(path == "pkg/a.py" for path, _caller in sites)


def test_unknown_query_reports_no_matches(tmp_path: Path) -> None:
    _root, project, db_path = indexed_project(tmp_path)

    report = CodeImpact(db_path).impact(project, "does-not-exist")

    assert report["files"] == []
    assert report["symbols"] == []
    assert report["notes"]


def test_impact_validates_query_and_project(tmp_path: Path) -> None:
    _root, project, db_path = indexed_project(tmp_path)
    impact = CodeImpact(db_path)

    try:
        impact.impact(project, "   ")
    except ValueError as error:
        assert "empty" in str(error)
    else:  # pragma: no cover
        raise AssertionError("empty query accepted")

    try:
        impact.impact(project, "helper", limit=0)
    except ValueError as error:
        assert "limit" in str(error)
    else:  # pragma: no cover
        raise AssertionError("zero limit accepted")


def _run(monkeypatch, argv: list[str], cwd: Path) -> None:
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.chdir(cwd)
    cli.main()


def test_cli_impact_text_and_json(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("BREEZY_TRACE_DATA_DIR", str(tmp_path / "data"))
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    ProjectRegistry().register(root)
    (root / "lib.py").write_text("def target():\n    return 1\n", encoding="utf-8")
    (root / "user.py").write_text(
        "from lib import target\n\n\nvalue = target()\n", encoding="utf-8"
    )
    PythonCodeIndex(ProjectRegistry().db_path).index(ProjectRegistry().find_by_path(root))

    _run(monkeypatch, ["breezy-trace", "code", "index"], root)
    _run(monkeypatch, ["breezy-trace", "code", "impact", "lib.py"], root)
    text = capsys.readouterr().out
    assert "lib.py" in text
    assert "depended on by" in text
    assert "user.py" in text

    _run(monkeypatch, ["breezy-trace", "code", "impact", "target", "--json"], root)
    payload = json.loads(capsys.readouterr().out)
    assert payload["command"] == "code-impact"
    symbol = payload["data"]["symbols"][0]
    assert symbol["qualified_name"] == "target"
    assert symbol["call_sites"][0]["path"] == "user.py"
