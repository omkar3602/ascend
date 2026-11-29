"""#104: `flask` in a worktree used the main checkout's .env, and so the live database. Runs the real
`flask` command on a copy of the code in a throwaway main-and-worktree layout, with throwaway databases."""
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

from app import ROOT

CODE = ("app.py", "apps", "core", "migrations", "today")


@pytest.fixture
def layout(tmp_path):
    """tmp/main (the checkout, with a .env) and tmp/main/.worktrees/branch (no .env)."""
    main, branch = tmp_path / "main", tmp_path / "main" / ".worktrees" / "branch"
    skip = shutil.ignore_patterns("instance", "browser_profiles", "demo", "debug", "tests", "__pycache__", "*.mov")
    for folder in (main, branch):
        folder.mkdir(parents=True)
        for name in CODE:
            src = os.path.join(ROOT, name)
            (shutil.copytree(src, folder / name, ignore=skip) if os.path.isdir(src) else shutil.copy(src, folder / name))
    (main / ".env").write_text(f"DATABASE_URL=sqlite:///{main / 'live.db'}\nSECRET_KEY=from-main\nLEADS_INBOX_TOKEN=from-main\n")
    return main, branch


def flask(cwd, *args, **env):
    drop = ("DATABASE_URL", "TEST_DATABASE_URL", "SECRET_KEY", "LEADS_INBOX_TOKEN", "FLASK_SKIP_DOTENV")
    base = {k: v for k, v in os.environ.items() if k not in drop and not k.endswith("_INSTANCE_DIR")}
    done = subprocess.run([sys.executable, "-m", "flask", "--app", "app", *args], cwd=cwd, capture_output=True, text=True,
                          env={**base, **env}, timeout=120)
    done.text = done.stdout + done.stderr
    return done


def revision(path):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    finally:
        conn.close()


SHOW = "import os; print([os.environ.get(k) for k in ('DATABASE_URL', 'SECRET_KEY', 'LEADS_INBOX_TOKEN')])"


def test_a_worktree_never_uses_the_main_checkouts_env(layout):
    main, branch = layout
    for command in (("db", "upgrade"), ("db", "downgrade"), ("db", "migrate", "-m", "x"), ("db", "stamp", "head")):
        done = flask(branch, *command)
        assert done.returncode != 0 and "Ascend reads only the .env beside its own app.py" in done.text, done.text[-600:]
        assert "from-main" not in done.text and "live.db" not in done.text       # names the file, never what's in it
    assert not (main / "live.db").exists()


def test_a_worktree_with_database_url_set_uses_that_and_nothing_else_of_mains(layout, tmp_path):
    main, branch = layout
    mine = f"sqlite:///{tmp_path / 'mine.db'}"
    done = flask(branch, "db", "upgrade", DATABASE_URL=mine)
    assert done.returncode == 0, done.text[-600:]
    assert revision(tmp_path / "mine.db") and not (main / "live.db").exists()
    (branch / "show.py").write_text(f"from app import create_app\n{SHOW}\n")
    done = subprocess.run([sys.executable, "-m", "flask", "--app", "show:create_app", "routes"], cwd=branch, capture_output=True, text=True,
                          env={**{k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "LEADS_INBOX_TOKEN")}, "DATABASE_URL": mine}, timeout=120)
    assert f"['{mine}', None, None]" in done.stdout, done.stdout[-300:] + done.stderr[-600:]


def test_the_live_url_set_by_hand_in_a_worktree_is_refused_too(layout):
    main, branch = layout
    assert flask(branch, "db", "upgrade", DATABASE_URL=f"sqlite:///{main / 'live.db'}").returncode != 0
    assert not (main / "live.db").exists()


def test_a_worktree_with_its_own_env_uses_it(layout):
    main, branch = layout
    (branch / ".env").write_text(f"DATABASE_URL=sqlite:///{branch / 'own.db'}\n")
    assert flask(branch, "db", "upgrade").returncode == 0
    assert revision(branch / "own.db") and not (main / "live.db").exists()


def test_the_main_checkout_works_as_before(layout):
    main, _ = layout
    assert flask(main, "db", "upgrade").returncode == 0 and revision(main / "live.db")
    assert flask(main / "core", "--version").returncode == 0


def test_the_servers_dont_look_for_other_envs_either():
    for path in ("app.py", os.path.join("tools", "preview.py")):
        with open(os.path.join(ROOT, path)) as fh:
            runs = [line for line in fh if "app.run(" in line]
        assert len(runs) == 1 and "load_dotenv=False" in runs[0], path
