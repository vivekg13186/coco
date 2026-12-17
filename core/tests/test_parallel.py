"""Parallel loops: `for item in parallel(items, workers=4):`."""
import threading
import time

import coco

HEAD = '''
import threading
import time
from coco import step, flow, log

@step
def slow(n: int) -> int:
    time.sleep(0.2)
    log("working on", n)
    return n * 10

@step
def thread_name() -> str:
    return threading.current_thread().name

@step
def boom(n: int) -> int:
    if n == 3:
        raise ValueError("bad item " + str(n))
    time.sleep(0.05)
    return n
'''


def run(body, inputs=None, **kw):
    prog = coco.compile(HEAD + body, name="w")
    return prog.run("main", inputs or {}, **kw)


def codes(body):
    return [(d.code, d.message) for d in coco.check(HEAD + body, name="w") if d.severity == "error"]


def test_items_run_at_the_same_time_and_results_are_collected_in_order():
    body = '''
@flow
def main(items: list) -> dict:
    for x in parallel(items, workers=4):
        r = slow(x)
        if x == 2:
            continue
        doubled = r * 2
    return {"r": r, "doubled": doubled, "last": x}
'''
    t0 = time.perf_counter()
    res = run(body, {"items": [1, 2, 3, 4, 5, 6, 7, 8]})
    took = time.perf_counter() - t0
    assert res.ok, res.error
    assert res.output["result"] == {"r": [10, 20, 30, 40, 50, 60, 70, 80],
                                    "doubled": [20, None, 60, 80, 100, 120, 140, 160], "last": 8}
    assert took < 1.0  # 8 x 0.2 s on 4 workers, not 1.6 s
    iters = [e for e in res.events if e.type == "loop.iteration"]
    assert sorted(e.payload["index"] for e in iters) == list(range(8))
    assert all(e.payload["parallel"] is True and e.payload["workers"] == 4 for e in iters)
    steps = [e for e in res.events if e.type == "step.completed"]
    assert sorted(e.path for e in steps) == sorted(f"main/for#0[{i}]/slow" for i in range(8))
    logs = [e for e in res.events if e.type == "log"]
    assert len(logs) == 8 and all(e.path.startswith("main/for#0[") for e in logs)
    seqs = [e.seq for e in res.events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)


def test_workers_limit_threads_and_default_is_four():
    body = '''
@flow
def main(items: list, n: int) -> dict:
    for x in parallel(items, n):
        name = thread_name()
    for y in parallel(items):
        other = thread_name()
    return {"one": name, "four": other}
'''
    res = run(body, {"items": list(range(6)), "n": 1})
    assert res.ok, res.error
    assert len(set(res.output["result"]["one"])) == 1
    assert 1 < len(set(res.output["result"]["four"])) <= 4


def test_first_failure_fails_the_loop_after_running_items_finish():
    body = '''
@flow
def main(items: list) -> dict:
    for x in parallel(items, workers=2):
        v = boom(x)
    return {"v": v}
'''
    res = run(body, {"items": [1, 2, 3, 4, 5, 6, 7, 8]})
    assert res.status == "failed" and "bad item 3" in res.error["message"]
    started = [e.payload["index"] for e in res.events if e.type == "loop.iteration"]
    assert len(started) < 8  # items not started yet were skipped


def test_nested_parallel_loops_collect_lists_of_lists():
    body = '''
@flow
def main() -> dict:
    for a in parallel([1, 2], workers=2):
        for b in parallel(range(3), workers=3):
            v = a * 10 + b
    return {"v": v}
'''
    res = run(body)
    assert res.ok, res.error
    assert res.output["result"]["v"] == [[10, 11, 12], [20, 21, 22]]


def test_cancel_stops_a_parallel_loop():
    body = '''
@flow
def main(items: list) -> dict:
    for x in parallel(items, workers=2):
        r = slow(x)
    return {"r": r}
'''
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    res = run(body, {"items": list(range(20))}, cancel=cancel)
    assert res.status == "cancelled"


def test_checker_rules():
    assert codes('''
@flow
def main(items: list) -> dict:
    total = 0
    for x in parallel(items):
        total = total + 1
    return {"t": total}
''')[0][0] == "E240"
    errs = codes('''
@flow
def main(items: list) -> dict:
    for x in parallel(items):
        if x:
            break
    return {"t": 1}
''')
    assert errs[0][0] == "E241" and "continue" in errs[0][1]
    assert codes('''
@flow
def main(items: list) -> dict:
    for x in parallel(items):
        return {"t": x}
    return {"t": 0}
''')[0][0] == "E241"
    assert codes('''
@flow
def main(items: list) -> dict:
    p = parallel(items)
    return {"t": p}
''')[0][0] == "E240"
    assert codes('''
@flow
def main(items: list) -> dict:
    for x in parallel(items, workers=0):
        r = slow(x)
    return {"r": r}
''')[0][0] == "E216"
    # a sequential loop inside a parallel one may break; new names are fine
    assert codes('''
@flow
def main(items: list) -> dict:
    for x in parallel(items):
        found = False
        for y in [1, 2]:
            if y == x:
                break
        r = slow(x)
    return {"r": r, "found": found}
''') == []


def test_bad_workers_at_run_time():
    body = '''
@flow
def main(items: list, n: int) -> dict:
    for x in parallel(items, n):
        r = slow(x)
    return {"r": r}
'''
    res = run(body, {"items": [1], "n": 100})
    assert res.status == "failed" and "workers must be a whole number from 1 to 64" in res.error["message"]
