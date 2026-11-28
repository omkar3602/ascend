"""./ascend writes two launchd agents (Phase 4): the website (app.py) and the
worker (worker.py), with the same environment. Runs `./ascend plist` with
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


def test_the_website_and_the_worker_are_separate_agents(home):
    web, worker = plist(home), plist(home, "worker")
    assert "<string>com.ascend.server</string>" in web and f"<string>{ROOT}/app.py</string>" in web
    assert "<string>com.ascend.worker</string>" in worker and f"<string>{ROOT}/worker.py</string>" in worker
    assert "/tmp/ascend-worker.log" in worker and "/tmp/ascend.log" in web
    assert "worker.py" not in web and "app.py" not in worker


def test_neither_agent_carries_a_dry_run_any_more(home):
    """#52: live or dry run is "Apply for real" in Settings, not the launchd environment."""
    for which in ((), ("worker",)):
        assert "DRY_RUN" not in plist(home, *which)
        assert "DRY_RUN" not in plist(home, *which, DRY_RUN="false")          # asking for it changes nothing
    old = plist(home).replace("<key>PORT</key>", "<key>DRY_RUN</key>\n        <string>false</string>\n        <key>PORT</key>")
    (home / "Library" / "LaunchAgents" / "com.ascend.server.plist").write_text(old)   # an agent installed before #52
    assert "DRY_RUN" not in plist(home) and "DRY_RUN" not in plist(home, "worker")
