"""core/locks.py (#171): one job at a time, and JSON saved whole."""
import json
import threading
import time

from core import locks


def test_the_second_caller_waits_for_the_first_and_is_told_so(tmp_path):
    path = str(tmp_path / "job.lock")
    order, firsts = [], []
    started = threading.Event()

    def run(name, hold):
        with locks.first_or_wait(path) as first:
            if name == "a":
                started.set()
            firsts.append((name, first))
            order.append(f"{name} in")
            time.sleep(hold)
            order.append(f"{name} out")
    a = threading.Thread(target=run, args=("a", 0.3))
    a.start()
    started.wait(5)
    b = threading.Thread(target=run, args=("b", 0))
    b.start()
    a.join(5)
    b.join(5)
    assert order == ["a in", "a out", "b in", "b out"]
    assert firsts == [("a", True), ("b", False)]
    with locks.first_or_wait(path) as first:   # free again: the next caller is first
        assert first


def test_write_json_leaves_no_temp_files_and_reads_back(tmp_path):
    path = str(tmp_path / "sub" / "status.json")
    threads = [threading.Thread(target=locks.write_json, args=(path, {"n": i})) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert json.loads(open(path).read())["n"] in range(8)
    assert [p.name for p in (tmp_path / "sub").iterdir()] == ["status.json"]
