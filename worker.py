"""Ascend's worker: every app's background work, in its own process (Phase 4).

    python worker.py        (launchd agent com.ascend.worker, started by ./ascend)

It runs AutoApply's apply worker and hourly scheduler, Duet's two inboxes, the
nightly clean-up of dismissed leads, the 10 AM summary and TailorKit's tailoring
queue, and serves no pages. The website (app.py) only writes rows (a queued job, a queued
tailoring run) and this process picks them up, so restarting the website never
interrupts an apply pass or a tailoring run. The queues are database rows, no
Redis: AutoApply's jobs with status "queued", TailorKit's resume_versions with
status "queued". The clocks are the existing poll loops, which survive the Mac
sleeping.

Exactly one worker may run: two would run the hourly scheduler twice.
"""
import logging
import signal
import sys
import threading

from app import create_app
from core import migrations

log = logging.getLogger("ascend.worker")


def main():
    app = create_app(background=True)
    migrations.warn_if_behind(app)   # says so loudly; never migrates by itself
    log.info("[worker] started: background work runs here, the website runs app.py")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())   # launchd's bootout
    try:
        while not stop.wait(5):
            pass
    except KeyboardInterrupt:
        pass
    log.info("[worker] stopping")
    return 0


if __name__ == "__main__":
    sys.exit(main())
