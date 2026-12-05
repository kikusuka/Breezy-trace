"""Enforce the ADR-001 layering: core <- services <- ui, cli on top.

Walks every module in ``src/breezy_trace`` and checks that each package only
imports the layers allowed to depend on it:

- ``core`` imports no other Breezy Trace package.
- ``services`` may import ``core`` only.
- ``ui`` may import ``core`` and ``services`` (never ``cli``).
- ``cli`` may import anything.
"""

import ast
from pathlib import Path

SRC = Path(__file__).parents[1] / "src" / "breezy_trace"

ALLOWED = {
    "core": frozenset(),
    "services": frozenset({"core"}),
    "ui": frozenset({"core", "services"}),
    "cli": frozenset({"core", "services", "ui", "cli"}),
}


def _layer(module: Path) -> str:
    parts = module.relative_to(SRC).parts
    # Root-level modules (__main__.py) sit above every layer, like cli.
    return parts[0] if len(parts) > 1 else "cli"


def _breezy_imports(path: Path) -> set[str]:
    """Top-level ``breezy_trace`` package names imported by ``path``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if len(parts) >= 2 and parts[0] == "breezy_trace":
                    found.add(parts[1])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            parts = node.module.split(".")
            if node.module == "breezy_trace":
                # from breezy_trace import cli -> cli (__version__ etc. are fine)
                found.update(
                    alias.name.split(".")[0]
                    for alias in node.names
                    if not alias.name.startswith("_")
                )
            elif len(parts) > 2 and parts[0] == "breezy_trace":
                # from breezy_trace.services.git import run_git -> services
                found.add(parts[1])
    found.discard("__init__")
    return found


def test_every_module_respects_the_layering() -> None:
    violations: list[str] = []
    for module in sorted(SRC.rglob("*.py")):
        if module.name == "__init__.py" and _layer(module) == module.parent.name:
            continue
        layer = _layer(module)
        for target in sorted(_breezy_imports(module)):
            if target == layer or target == "__init__":
                continue
            if target not in ALLOWED[layer]:
                violations.append(
                    f"{module.relative_to(SRC)} ({layer}) imports breezy_trace.{target}"
                )
    assert not violations, "Layering violations:\n" + "\n".join(violations)


def test_layers_exist_with_expected_modules() -> None:
    for layer in ("core", "services", "ui", "cli"):
        assert (SRC / layer / "__init__.py").is_file(), f"missing {layer}/__init__.py"
    for module in ("models", "time", "events", "config", "database", "backup", "series"):
        assert (SRC / "core" / f"{module}.py").is_file(), f"missing core/{module}.py"
    assert (SRC / "ui" / "app.py").is_file()
    assert (SRC / "cli" / "__init__.py").is_file()
