"""The rule that keeps Ascend splittable: an app may import from core, never
from another app, and core imports no app. Only the root app.py wires apps
together."""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
APPS = sorted(p.name for p in (ROOT / "apps").iterdir() if (p / "__init__.py").exists())


def _imports(path):
    tree = ast.parse(path.read_text(), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module
        elif isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)


def _offenders(folder, allowed_app):
    bad = []
    for path in sorted(folder.rglob("*.py")):
        for module in _imports(path):
            parts = module.split(".")
            if parts[0] == "apps" and len(parts) > 1 and parts[1] != allowed_app:
                bad.append(f"{path.relative_to(ROOT)}: {module}")
    return bad


def test_apps_never_import_another_app():
    bad = [line for app in APPS for line in _offenders(ROOT / "apps" / app, app)]
    assert not bad, "\n".join(bad)


def test_core_imports_no_app():
    bad = _offenders(ROOT / "core", allowed_app=None)
    assert not bad, "\n".join(bad)
