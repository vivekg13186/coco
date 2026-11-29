import datetime as dt
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from coco_server import Settings, create_app
from coco_server.schedules import iso, parse_iso

EXAMPLES = Path(__file__).parent.parent.parent / "examples"
API = "/api/v1"
UTC = dt.timezone.utc


@pytest.fixture
def app(tmp_path):
    s = Settings(db_path=str(tmp_path / "coco.db"), max_runs=2, api_token=None, wait_timeout_s=10, scheduler=False)
    return create_app(s)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        c.post(f"{API}/workflows", json={"name": "hello", "source": (EXAMPLES / "hello.coco").read_text()})
        yield c


def engine(client):
    return client.app.state.engine


def wait_done(client, run_id):
    fut = engine(client).runs.future(run_id)
    if fut:
        fut.result(timeout=10)
    return client.get(f"{API}/runs/{run_id}").json()


def make(client, **kw):
    body = {"name": "greet", "workflow": "hello", "flow": "main", "trigger": "*/5 * * * *", "timezone": "UTC",
            "input": {"name": "Ada"}} | kw
    r = client.post(f"{API}/schedules", json=body)
    assert r.status_code == 201, r.json()
    return r.json()


def test_create_list_update_delete(client):
    s = make(client, description="every five minutes")
    assert s["summary"] == "Every 5 minutes" and s["enabled"] and s["workflow"] == "hello"
    nxt = parse_iso(s["next_run_at"])
    assert nxt.minute % 5 == 0 and nxt > dt.datetime.now(UTC)
    assert s["env"] is None  # the default environment

    items = client.get(f"{API}/schedules").json()["items"]
    assert [x["name"] for x in items] == ["greet"]
    assert client.get(f"{API}/schedules?workflow=hello").json()["items"][0]["id"] == s["id"]

    upd = client.put(f"{API}/schedules/{s['id']}", json={"trigger": "@daily", "timezone": "Europe/Amsterdam"}).json()
    assert upd["summary"] == "At 00:00" and upd["next_run_at"] != s["next_run_at"]
    off = client.put(f"{API}/schedules/greet", json={"enabled": False}).json()
    assert off["enabled"] is False and off["next_run_at"] is None
    on = client.put(f"{API}/schedules/greet", json={"enabled": True}).json()
    assert on["next_run_at"]

    assert client.delete(f"{API}/schedules/greet").status_code == 204
    assert client.get(f"{API}/schedules/greet").status_code == 404


def test_validation(client):
    bad = client.post(f"{API}/schedules", json={"name": "x", "workflow": "hello", "flow": "main", "trigger": "61 * * * *"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_trigger"
    bad = client.post(f"{API}/schedules", json={"name": "x", "workflow": "hello", "flow": "nope", "trigger": "@daily"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "unknown_flow"
    bad = client.post(f"{API}/schedules", json={"name": "x", "workflow": "hello", "flow": "main", "trigger": "@daily",
                                                "timezone": "Mars/Base"})
    assert bad.json()["error"]["message"].startswith("unknown time zone")
    bad = client.post(f"{API}/schedules", json={"name": "x", "workflow": "hello", "flow": "main", "trigger": "@daily",
                                                "env": "nope"})
    assert bad.status_code == 404 and bad.json()["error"]["code"] == "env_not_found"
    make(client)
    dup = client.post(f"{API}/schedules", json={"name": "greet", "workflow": "hello", "flow": "main", "trigger": "@daily"})
    assert dup.status_code == 409


def test_preview_and_timezones(client):
    p = client.post(f"{API}/schedules/preview", json={"trigger": "0 9 * * mon-fri", "timezone": "Europe/Amsterdam",
                                                       "count": 3}).json()
    assert p["valid"] and p["summary"] == "At 09:00, Monday to Friday" and len(p["next"]) == 3
    bad = client.post(f"{API}/schedules/preview", json={"trigger": "nonsense"}).json()
    assert bad["valid"] is False and "5 fields" in bad["error"]
    tz = client.get(f"{API}/timezones").json()
    assert "Europe/Amsterdam" in tz["items"] and tz["items"][0] == "UTC"


def test_tick_starts_due_runs_and_advances(client):
    s = make(client, trigger="@every 10m")
    planned = parse_iso(s["next_run_at"])
    sched = engine(client).scheduler
    assert sched.tick(planned - dt.timedelta(seconds=1)) == []
    started = sched.tick(planned + dt.timedelta(seconds=2))
    assert len(started) == 1
    run = wait_done(client, started[0])
    assert run["status"] == "succeeded" and run["trigger"] == "schedule" and run["schedule_name"] == "greet"
    assert run["output"] == {"result": "Hello, Ada!, Hello, Ada!"}
    after = client.get(f"{API}/schedules/greet").json()
    assert parse_iso(after["next_run_at"]) == planned + dt.timedelta(minutes=10)
    assert after["last_run_id"] == started[0] and after["last_run_status"] == "succeeded"
    # the same occurrence never fires twice
    assert sched.tick(planned + dt.timedelta(seconds=3)) == []
    runs = client.get(f"{API}/runs", params={"schedule_id": s["id"]}).json()
    assert runs["total"] == 1


def test_misfire_policies(client):
    a = make(client, name="catch_up", trigger="@hourly")
    b = make(client, name="skip_missed", trigger="@hourly", misfire="skip")
    sched = engine(client).scheduler
    late = parse_iso(a["next_run_at"]) + dt.timedelta(hours=3, minutes=5)
    started = sched.tick(late)
    assert len(started) == 1  # one catch-up run, not three
    wait_done(client, started[0])
    ca = client.get(f"{API}/schedules/catch_up").json()
    sb = client.get(f"{API}/schedules/skip_missed").json()
    assert "Caught up the missed run" in ca["last_message"]
    assert "Skipped the run" in sb["last_message"] and sb["last_run_id"] is None
    # both move on to the next hour after `late`
    assert parse_iso(ca["next_run_at"]) == late.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)
    assert ca["next_run_at"] == sb["next_run_at"]


def test_overlap_skip_and_allow(client):
    slow = ('import time\nfrom coco import step, flow\n@step\ndef nap() -> None:\n    time.sleep(0.6)\n'
            '@flow\ndef main() -> None:\n    nap()\n')
    client.post(f"{API}/workflows", json={"name": "slow", "source": slow})
    make(client, name="skipper", workflow="slow", flow="main", trigger="@every 1m", input={})
    make(client, name="allower", workflow="slow", flow="main", trigger="@every 1m", input={}, overlap="allow")
    sched = engine(client).scheduler
    t1 = parse_iso(client.get(f"{API}/schedules/skipper").json()["next_run_at"])
    first = sched.tick(t1 + dt.timedelta(seconds=1))
    assert len(first) == 2
    second = sched.tick(t1 + dt.timedelta(minutes=1, seconds=1))  # previous runs still sleeping
    assert len(second) == 1
    assert "previous run was still active" in client.get(f"{API}/schedules/skipper").json()["last_message"]
    for rid in first + second:
        wait_done(client, rid)


def test_once_disables_itself(client):
    when = (dt.datetime.now(UTC) + dt.timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    s = make(client, name="one_off", trigger=f"@once {when}")
    planned = parse_iso(s["next_run_at"])
    started = engine(client).scheduler.tick(planned + dt.timedelta(seconds=1))
    wait_done(client, started[0])
    after = client.get(f"{API}/schedules/one_off").json()
    assert after["enabled"] is False and after["next_run_at"] is None
    again = client.put(f"{API}/schedules/one_off", json={"enabled": True}).json()
    assert again["enabled"] and again["next_run_at"] == s["next_run_at"]  # still in the future: allowed
    past = client.post(f"{API}/schedules", json={"name": "late", "workflow": "hello", "flow": "main",
                                                  "trigger": "@once 2020-01-01 09:00"})
    assert past.status_code == 422 and "in the past" in past.json()["error"]["message"]


def test_run_now_and_failures_are_recorded(client):
    s = make(client)
    r = client.post(f"{API}/schedules/{s['id']}/run")
    assert r.status_code == 201 and r.json()["trigger"] == "manual" and r.json()["schedule_id"] == s["id"]
    wait_done(client, r.json()["id"])
    # the workflow breaks: the schedule records why its run could not start
    client.put(f"{API}/workflows/hello", json={"source": "from coco import flow\n@flow\ndef main() -> int:\n    pass\n"})
    planned = parse_iso(client.get(f"{API}/schedules/greet").json()["next_run_at"])
    assert engine(client).scheduler.tick(planned + dt.timedelta(seconds=1)) == []
    msg = client.get(f"{API}/schedules/greet").json()["last_message"]
    assert "Could not start" in msg and "has errors" in msg


def test_deleting_workflow_deletes_its_schedules(client):
    make(client)
    assert client.delete(f"{API}/workflows/hello").status_code == 204
    assert client.get(f"{API}/schedules").json()["items"] == []


def test_scheduler_thread_runs_on_its_own(tmp_path):
    s = Settings(db_path=str(tmp_path / "t.db"), api_token=None, scheduler=True)
    s.scheduler_tick_s = 0.05
    app = create_app(s)
    with TestClient(app) as c:
        c.post(f"{API}/workflows", json={"name": "hello", "source": (EXAMPLES / "hello.coco").read_text()})
        s1 = make(c, trigger="@every 1m")
        assert c.get(f"{API}/health").json()["scheduler"] is True
        # pull the next run into the past, then let the thread find it
        db = app.state.engine.db
        with db.tx() as conn:
            conn.execute("UPDATE schedule SET next_run_at = ? WHERE id = ?",
                         (iso(dt.datetime.now(UTC) - dt.timedelta(seconds=5)), s1["id"]))
        deadline = time.time() + 5
        while time.time() < deadline and not c.get(f"{API}/schedules/greet").json()["last_run_id"]:
            time.sleep(0.05)
        rid = c.get(f"{API}/schedules/greet").json()["last_run_id"]
        assert rid
        wait_done(c, rid)


def test_recipes_api(client):
    items = client.get(f"{API}/recipes").json()["items"]
    conf = next(i for i in items if i["name"] == "confluence")
    assert conf["is_valid"] and conf["usage"] == "from recipes import confluence"
    assert conf["steps"][0]["name"] == "update_page" and "storage format" in conf["steps"][0]["doc"]
    full = client.get(f"{API}/recipes/confluence").json()
    assert "def update_page" in full["source"]
    assert client.get(f"{API}/recipes/nope").status_code == 404
    # a workflow using the recipe validates
    src = ("from coco import flow\nfrom recipes import confluence\n@flow\ndef publish(html: str) -> dict:\n"
           "    page = confluence.update_page(\"Notes\", \"ENG\", html)\n    return page\n")
    r = client.post(f"{API}/workflows", json={"name": "publisher", "source": src}).json()
    assert r["current_version"]["is_valid"] is True
