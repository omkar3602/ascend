"""./ascend writes two launchd agents (Phase 4): the website (app.py) and the
worker (worker.py), always with the same DRY_RUN. Runs `./ascend plist` with
a throwaway HOME, so nothing touches ~/Library/LaunchAgents or launchd."""
import os
import subprocess

import pytest

from app import ROOT


@pytest.fixture
def home(tmp_path):
    (tmp_path / "Library" / "LaunchAgents").mkdir(parents=True)
    return tmp_path


def plist(home, *args, **env):
    run_env = {k: v for k, v in os.environ.items() if k != "DRY_RUN"}
    run_env.update(HOME=str(home), ASCEND_HOME=ROOT, **env)
    done = subprocess.run([os.path.join(ROOT, "ascend"), "plist", *args], capture_output=True, text=True,
                          env=run_env, timeout=30)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _dry_run(text):
    return text.split("<key>DRY_RUN</key>")[1].split("<string>")[1].split("</string>")[0]


def test_the_website_and_the_worker_are_separate_agents(home):
    web, worker = plist(home), plist(home, "worker")
    assert "<string>com.ascend.server</string>" in web and f"<string>{ROOT}/app.py</string>" in web
    assert "<string>com.ascend.worker</string>" in worker and f"<string>{ROOT}/worker.py</string>" in worker
    assert "/tmp/ascend-worker.log" in worker and "/tmp/ascend.log" in web
    assert "worker.py" not in web and "app.py" not in worker


def test_both_get_the_same_mode_and_a_first_install_is_a_dry_run(home):
    assert _dry_run(plist(home)) == _dry_run(plist(home, "worker")) == "true"
    assert _dry_run(plist(home, DRY_RUN="false")) == _dry_run(plist(home, "worker", DRY_RUN="false")) == "false"


def test_without_dry_run_both_keep_the_installed_mode(home):
    live = plist(home, DRY_RUN="false")
    (home / "Library" / "LaunchAgents" / "com.ascend.server.plist").write_text(live)   # installed before Phase 4: web only
    assert _dry_run(plist(home)) == _dry_run(plist(home, "worker")) == "false"
