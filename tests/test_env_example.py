"""#70: .env.example lists every setting .env can hold, with the code's own defaults. It had gone stale
(no DATABASE_URL, no inbox), so a new os.environ read must be added there, or to NOT_FOR_ENV below."""
import ast
import glob
import os
import re

import pytest

from app import ROOT
from core import backup, github_inbox

NOT_FOR_ENV = {
    "PORT", "TZ", "VAPID_CONTACT_EMAIL",   # ./ascend writes them into the launchd plists, which win over .env
    "ASCEND_DEBUG",                        # by hand only
    "FLASK_RUN_FROM_CLI",                  # set by the flask command itself (core/env.py)
    "ASCEND_SETTINGS_FILE", "AUTOAPPLY_INSTANCE_DIR", "LEADPURSUIT_INSTANCE_DIR", "TAILORKIT_INSTANCE_DIR",   # tests
}


def _read_names():
    """{name: the string defaults it's read with} for every os.environ read in the suite's code."""
    files = [os.path.join(ROOT, f) for f in ("app.py", "worker.py")]
    for folder in ("apps", "core", "migrations", "today", "tools"):
        files += glob.glob(os.path.join(ROOT, folder, "**", "*.py"), recursive=True)
    found = {}
    for path in files:
        if "tests" in os.path.relpath(path, ROOT).split(os.sep):
            continue
        with open(path) as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ast.unparse(node.func) in ("os.environ.get", "os.getenv"):
                args = node.args
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and ast.unparse(node.value) == "os.environ":
                args = [node.slice]
            else:
                continue
            values = [a.value if isinstance(a, ast.Constant) else None for a in args]
            if isinstance(values[0], str):
                found.setdefault(values[0], set()).update(v for v in values[1:] if v)
    return found


def _listed():
    """{name: (value, optional)} from .env.example; optional ones are commented out."""
    with open(os.path.join(ROOT, ".env.example")) as fh:
        lines = re.findall(r"^(# )?([A-Z][A-Z0-9_]*)=(.*)$", fh.read(), re.M)
    assert len({name for _, name, _ in lines}) == len(lines), "a name is listed twice"
    return {name: (value.strip(), bool(hash_)) for hash_, name, value in lines}


def test_it_lists_every_setting_the_code_reads_and_no_others():
    read, listed = set(_read_names()), set(_listed())
    assert NOT_FOR_ENV <= read                                    # or drop the leftover from NOT_FOR_ENV
    assert read - NOT_FOR_ENV - listed == set(), "add to .env.example"
    assert listed - read == set(), "nothing reads these: take them out of .env.example"
    assert listed & NOT_FOR_ENV == set()


def test_the_optional_ones_show_the_codes_own_default(monkeypatch):
    monkeypatch.delenv("LEADS_INBOX_AT", raising=False)
    read = _read_names()
    defaults = {**{name: values for name, values in read.items() if values},
                "LEADS_INBOX_AT": {"%02d:%02d" % github_inbox.check_time()}, "PG_DUMP": set(backup.PG_DUMP_PLACES)}
    optional = {name: value for name, (value, is_optional) in _listed().items() if is_optional}
    assert {name for name in optional if name not in defaults} == {"TSENTA_MCP_TOKEN"}     # no default: the sign-in
    for name, value in optional.items():
        assert value in defaults.get(name, {""}), name


def test_the_ones_to_fill_in_are_the_ones_a_feature_needs():
    assert {name for name, (_, optional) in _listed().items() if not optional} == {
        "DATABASE_URL", "SECRET_KEY", "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "RESUME_EMAILS",
        "LEADS_INBOX_REPO", "LEADS_INBOX_TOKEN"}


@pytest.mark.parametrize("name", ["SECRET_KEY", "AZURE_OPENAI_API_KEY", "LEADS_INBOX_TOKEN", "TSENTA_MCP_TOKEN"])
def test_it_holds_no_secrets(name):
    assert _listed()[name][0] == ""
