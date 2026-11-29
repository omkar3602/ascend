"""#83: ./ascend restart left the worker off when launchd took more than a second to remove the old one.
Runs the real script against a stand-in launchctl (and curl, tailscale, lsof, plutil), so nothing touches
launchd, the live services or ~/Library/LaunchAgents."""
import os
import re
import stat
import subprocess

import pytest

from app import ROOT

# A label is a file in $FAKE: "up", or "removing N" (gone after N more looks). As launchd does:
# bootout returns at once, and bootstrap fails with 5 while the label is still there.
LAUNCHCTL = r'''#!/usr/bin/env bash
echo "$*" >> "$FAKE/calls"
case "$1" in
  print) label="${2##*/}"; f="$FAKE/$label"
    [ -f "$f" ] || exit 1
    state="$(cat "$f")"
    case "$state" in
      "removing 0") rm -f "$f"; exit 1 ;;
      removing*) echo "removing $(( ${state#removing } - 1 ))" > "$f" ;;
    esac
    [ -f "$FAKE/crash-$label" ] || printf '\tpid = 4242\n'
    exit 0 ;;
  bootout) label="${2##*/}"; echo "removing $(cat "$FAKE/slow-$label" 2>/dev/null || echo 0)" > "$FAKE/$label" ;;
  bootstrap) label="$(basename "$3" .plist)"
    left="$(cat "$FAKE/refuse-$label" 2>/dev/null || echo 0)"
    if [ -f "$FAKE/$label" ] || [ "$left" -gt 0 ]; then
      echo $(( left > 0 ? left - 1 : 0 )) > "$FAKE/refuse-$label"
      echo "Bootstrap failed: 5: Input/output error" >&2; exit 5
    fi
    echo up > "$FAKE/$label" ;;
  load) echo "Load failed: 5: Input/output error" >&2 ;;
esac
'''


class Fake:
    def __init__(self, tmp_path):
        self.dir, self.bin, self.repo = tmp_path / "fake", tmp_path / "bin", tmp_path / "repo"
        for d in (self.dir, self.bin, self.repo / ".venv" / "bin", self.repo / "instance", tmp_path / "Library" / "LaunchAgents"):
            d.mkdir(parents=True)
        for name, body in {"launchctl": LAUNCHCTL, "curl": "#!/bin/sh\nprintf 200\n", "tailscale": "#!/bin/sh\nexit 0\n",
                           "lsof": "#!/bin/sh\nexit 1\n", "plutil": "#!/bin/sh\nexit 0\n"}.items():
            self._script(self.bin / name, body)
        (self.repo / "app.py").write_text("")
        self._script(self.repo / ".venv" / "bin" / "python", "#!/bin/sh\necho backed-up\n")
        self._script(self.repo / ".venv" / "bin" / "flask", "#!/bin/sh\necho flask \"$@\"\n")
        self.env = {**os.environ, "HOME": str(tmp_path), "FAKE": str(self.dir), "ASCEND_HOME": str(self.repo),
                    "PATH": f"{self.bin}:{os.environ['PATH']}", "ASCEND_STOP_WAIT": "2", "ASCEND_RETRY_WAIT": "0",
                    "ASCEND_UP_WAIT": "1", "ASCEND_SETTLE": "0"}

    def _script(self, path, body):
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def set(self, name, value=""):
        (self.dir / name).write_text(str(value))

    def run(self, *args):
        done = subprocess.run([os.path.join(ROOT, "ascend"), *args], capture_output=True, text=True, env=self.env, timeout=60)
        done.text = re.sub(r"\x1b\[[0-9;]*m", "", done.stdout + done.stderr)
        return done

    def state(self, label):
        f = self.dir / label
        return f.read_text().strip() if f.exists() else "gone"

    def calls(self, verb):
        return [c for c in (self.dir / "calls").read_text().splitlines() if c.startswith(verb)]


WEB, WORKER = "com.ascend.server", "com.ascend.worker"


@pytest.fixture
def fake(tmp_path):
    f = Fake(tmp_path)
    assert f.run("start").returncode == 0
    (f.dir / "calls").write_text("")
    return f


def test_a_slow_stop_is_waited_for(fake):
    """The bug: the old worker takes a while to go. It must be gone before the new one is started, and only once."""
    fake.set(f"slow-{WORKER}", 5)
    fake.set(f"slow-{WEB}", 3)
    done = fake.run("restart")
    assert done.returncode == 0, done.text
    assert fake.state(WEB) == fake.state(WORKER) == "up"
    assert len(fake.calls("bootstrap")) == 2 and "refused" not in done.text      # no failed start along the way
    assert "worker:   running (pid 4242)" in done.text


def test_a_refused_start_is_tried_again(fake):
    fake.set(f"refuse-{WORKER}", 2)
    done = fake.run("restart")
    assert done.returncode == 0 and fake.state(WORKER) == "up"
    assert done.text.count("launchd refused to start the worker, trying again") == 2
    assert len(fake.calls(f"bootstrap gui/{os.getuid()} {fake.env['HOME']}/Library/LaunchAgents/{WORKER}")) == 3


def test_a_start_that_keeps_failing_is_loud_and_keeps_the_other_running(fake):
    fake.set(f"refuse-{WEB}", 99)
    done = fake.run("restart")
    assert done.returncode == 1
    assert "error: not everything is running:" in done.text
    assert "the web isn't running: launchd refused it 3 times (Bootstrap failed: 5: Input/output error)" in done.text
    assert fake.state(WORKER) == "up" and "the worker isn't" not in done.text       # the first failing doesn't stop the second


def test_one_that_never_stops_or_crashes_is_named(fake):
    fake.set(f"slow-{WORKER}", 9999)
    done = fake.run("restart")
    assert done.returncode == 1 and "the worker is still stopping after 2s, so it wasn't started again" in done.text
    fake.set(WORKER, "up")
    fake.set(f"slow-{WORKER}", 0)
    fake.set(f"crash-{WORKER}")                                                     # loaded, but with no pid
    done = fake.run("restart", "worker")
    assert done.returncode == 1 and "the worker was started but isn't up - see why: ./ascend logs" in done.text
    assert "worker:   not up" in done.text
    assert not fake.calls(f"bootout gui/{os.getuid()}/{WEB}")[1:]                   # restart worker left the website alone


def test_stop_waits_and_says_so_if_it_cant(fake):
    fake.set(f"slow-{WORKER}", 4)
    done = fake.run("stop")
    assert done.returncode == 0 and fake.state(WEB) == fake.state(WORKER) == "gone"
    assert "stopped the worker" in done.text and "stopped the web" in done.text
    assert fake.run("start").returncode == 0                                          # so a start right after is safe
    fake.set(f"slow-{WEB}", 9999)
    done = fake.run("stop")
    assert done.returncode == 1 and "still stopping after 2s: web" in done.text and fake.state(WORKER) == "gone"


def test_status_has_a_line_for_every_app(fake):
    """#106: DreamList was missing."""
    text = fake.run("status").text
    for app in ("AutoApply", "LeadPursuit", "DreamList", "TailorKit"):
        assert re.search(rf"^  {app} +responding", text, re.M), (app, text)


def test_ascend_says_nothing_about_dry_run(fake):
    """The mode is Settings' (#52): ./ascend neither controls it nor reports it."""
    (fake.repo / "instance" / "settings.json").write_text('{"autoapply.live": true}')
    for args in (("status",), ("restart",), ("migrate",), ("stop",), ("start",), ("help",)):
        text = fake.run(*args).text.lower()
        assert not re.search(r"dry.?run|apply for real|applying:|autoapply's mode|keeps the mode", text), (args, text)
    assert "flask --app app db upgrade" in fake.run("migrate").text


def test_only_the_worker_logs_the_mode(tmp_path, caplog, monkeypatch):
    """A migrate loads the app, so this line used to show there (and in every tool and the website)."""
    import logging
    from app import create_app
    from apps.autoapply import web as autoapply_web
    from apps.tailorkit.services import jobs
    from core.daily import DailyJob
    from tests.dbutil import fresh_url
    for name in ("start_apply_worker", "start_auto_apply_schedule"):
        monkeypatch.setattr(autoapply_web, name, lambda app: None)
    monkeypatch.setattr(DailyJob, "start", lambda self, app: None)
    monkeypatch.setattr(jobs, "start_runners", lambda app: None)
    monkeypatch.setattr(jobs, "requeue_interrupted", lambda: None)
    caplog.set_level(logging.INFO)
    create_app({"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path)})
    assert "Apply for real is" not in caplog.text
    create_app({"SQLALCHEMY_DATABASE_URI": fresh_url(tmp_path, "b.db")}, background=True)
    assert "Apply for real is off" in caplog.text
