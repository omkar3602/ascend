"""One job at a time, across threads and processes (#171), and JSON files saved whole.

The 9:55 AM inbox job and the 10 AM summary both check each inbox; when the Mac
sleeps through both, they fire on the same wake. `first_or_wait` lets the first
caller run and makes the second wait for it, then tells it the work is already
done, so it neither repeats the work nor writes its own status over the first's.
"""
import fcntl
import json
import os
import tempfile
import threading
from contextlib import contextmanager

_guard = threading.Lock()
_locks = {}


@contextmanager
def first_or_wait(path):
    """Yields True to the caller that got the lock first. A caller that found it held
    waits until it's free and gets False: another caller just did the work."""
    with _guard:
        thread_lock = _locks.setdefault(os.path.abspath(path), threading.Lock())
    first = thread_lock.acquire(blocking=False)
    if not first:
        thread_lock.acquire()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a+") as fh:   # the file lock covers another process (a manual run)
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                first = False
                fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield first
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
    finally:
        thread_lock.release()


def write_json(path, data, **dump_args):
    """Save JSON whole: a temp file of its own beside `path`, then a rename. Two writers
    can't remove each other's temp file, and a reader never sees half a file."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=folder, prefix=os.path.basename(path) + ".",
                                     suffix=".tmp", delete=False) as fh:
        tmp = fh.name
        try:
            json.dump(data, fh, **dump_args)
        except BaseException:
            fh.close()
            os.unlink(tmp)
            raise
    os.replace(tmp, path)
