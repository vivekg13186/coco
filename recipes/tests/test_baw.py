"""The BAW recipe against a small fake BAW (CSRF login, service start/getData, task get/assign)."""
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import pytest

import coco

FLOW = '''
from coco import flow, log
from recipes import baw

@flow
def onboard(name: str, task_id: str, user: str) -> dict:
    run = baw.start_service("HR@Create Requisition", {"name": name, "count": 2})
    values = baw.get_service_data(run["key"], "requisition")
    task = baw.get_task(task_id)
    done = baw.assign_task(task_id, to_user=user)
    return {"status": run["status"], "values": values, "before": task["assigned_to"], "after": done["assigned_to"]}
'''


class FakeBaw:
    def __init__(self):
        self.requests: list[tuple[str, str, dict, dict, dict]] = []
        self.tokens = 0
        self.expire_once = False
        self.messages: list[str] = []
        self.procs: dict[str, dict] = {}
        self.failed: list[dict] = []
        self.utasks = {"2078.3": {"id": "2078.3", "name": "Check stock", "display_name": "Check stock for 5",
                                  "state": "ready", "owner": None, "process_id": "2072.3", "process_name": "Order 5",
                                  "due_date": "2026-12-05T13:00:00Z", "assignments": {},
                                  "input": [{"name": "orderNumber", "data": "5"}], "output": []}}
        self.tasks = {"53": {"tkiid": "53", "piid": "41", "name": "Approve requisition", "state": "STATE_READY",
                             "status": "Received", "assignedTo": "HR Team", "assignedToType": "group",
                             "data": {}, "actions": ["ACTION_CLAIM"]}}

    def handle(self, method, path, query, form, body, headers):
        self.requests.append((method, path, {**query, **form}, body or {}, headers))
        q = {**query, **form}
        if headers.get("Authorization") == "Bearer iam-token":
            return 401, {"error_number": "CWTBG0577E", "error_message": "Unauthorized"}
        if path == "/bpm/system/login":
            assert body["refresh_groups"] is False and body["requested_lifetime"] == 7200  # Swagger names
            self.tokens += 1
            return 200, {"csrf_token": f"tok{self.tokens}", "expiration": 7200}
        if method in ("POST", "PUT") and path.startswith("/rest/") and headers.get("Origin") != BASE \
                and "form-urlencoded" in (headers.get("Content-Type") or ""):
            return 403, "This request was blocked during CSRF Filtering!"
        if headers.get("BPMCSRFToken") != f"tok{self.tokens}" or self.expire_once:
            self.expire_once = False
            return 403, {"status": "error", "Data": {"errorNumber": "CWTBG0651E",
                                                     "errorMessage": "CWTBG0651E: The request was blocked"}}
        if path.startswith("/rest/bpm/wle/v1/service/"):
            sid = unquote(path.rsplit("/", 1)[1])
            if q.get("action") == "start":
                if sid != "HR@Create Requisition":
                    return 404, {"status": "error", "Data": {"errorNumber": "CWTBG0019E",
                                                             "errorMessage": f"Service {sid} not found"}}
                params = json.loads(q.get("params", "{}"))
                return 200, {"status": "200", "data": {"serviceStatus": "end", "key": "@2", "step": "End",
                                                       "data": {"requisition": {"name": params["name"], "count": params["count"]}}}}
            if q.get("action") == "getData":
                assert sid == "@2"
                return 200, {"status": "200", "data": {"result": json.dumps({"requisition": {"name": "Ada"}}),
                                                       "resultMap": {"requisition": {"name": "Ada"}}}}
        if path.startswith("/rest/bpm/wle/v1/task/"):
            tid = path.rsplit("/", 1)[1]
            t = self.tasks.get(tid)
            if t is None:
                return 404, {"status": "error", "Data": {"errorNumber": "CWTBG0043E", "errorMessage": f"Task {tid} not found"}}
            if method == "PUT" and q.get("action") == "assign":
                if "toUser" in q:
                    t.update(assignedTo=q["toUser"], assignedToType="user", state="STATE_CLAIMED")
                elif "back" in q:
                    t.update(assignedTo="HR Team", assignedToType="group")
            return 200, {"status": "200", "data": t}
        if path == "/rest/bpm/wle/v1/processApps":
            return 200, {"status": "200", "data": {"processAppsList": [APP]}}
        if path == "/rest/bpm/wle/v1/toolkit":
            return 200, {"status": "200", "data": {"processAppsList": [{**APP, "shortName": "SYSD", "name": "System Data"}]}}
        if path == "/rest/bpm/wle/v1/process/41":
            return 200, {"status": "200", "data": {"piid": "41", "name": "Requisition 41", "state": "STATE_RUNNING",
                                                   "executionState": "Active", "processAppAcronym": "HR",
                                                   "snapshotName": "v3", "variables": {"requisition": {"name": "Ada"}},
                                                   "tasks": [self.tasks["53"]]}}
        if path == "/rest/bpm/wle/v1/process" and q.get("action") == "sendMessage":
            self.messages.append(q["message"])
            return 200, {"status": "200", "data": {"messageSent": True}}
        if path == "/bpm/processes" and method == "POST":
            if q.get("model") != "OrderManagement":
                return 404, {"error_number": "CWTBG0560E", "error_message": f"model {q.get('model')} not found"}
            self.procs["2072.3"] = {"id": "2072.3", "name": "Order 5", "state": "running", "model": q["model"],
                                    "container": q["container"], "container_name": "Order Mgmt", "version": "V1",
                                    "creation_time": "2026-12-04T13:00:00Z", "due_date": "2026-12-05T13:00:00Z",
                                    "input": (body or {}).get("input", []),
                                    "internal": [{"name": "approved", "data": False}], "output": []}
            return 201, self.procs["2072.3"]
        if path == "/bpm/processes" and method == "GET":
            items = [p for p in self.procs.values()
                     if (not q.get("states") or p["state"] in q["states"].split(","))
                     and (not q.get("containers") or p["container"] in q["containers"].split(","))]
            return 200, {"processes": items, "previous": None, "next": None}
        if path.startswith("/bpm/processes/"):
            pid = path.rsplit("/", 1)[1]
            if method == "DELETE":
                self.procs.pop(pid, None)
                return 204, None
            p = self.procs[pid]
            return 200, {**p, "actions": ["suspend", "terminate"]} if "actions" in q.get("optional_parts", "") else p
        if path == "/bpm/user-tasks":
            return 200, {"previous": None, "next": "/bpm/user-tasks?offset=1", "user_task_instances": [t for t in self.utasks.values()
                                        if t["state"] in q.get("states", "ready").split(",")
                                        and (not q.get("process_id") or t["process_id"] == q["process_id"])]}
        if path.startswith("/bpm/user-tasks/"):
            parts = path.split("/")
            t = self.utasks[parts[3]]
            if len(parts) == 5 and parts[4] == "claim":
                t.update(state="claimed", owner="deadmin")
            elif len(parts) == 5 and parts[4] == "complete":
                t["state"] = "completed"
                t["output"] = body["output"]
            elif len(parts) == 5 and parts[4] == "fail":
                self.failed.append(body)
                t["state"] = "failed"
            return 200, t
        return 404, {"status": "error", "Data": {"errorMessage": f"no route {method} {path}"}}


BASE = ""
APP = {"shortName": "HR", "name": "Hiring", "description": "", "defaultVersion": "Main", "ID": "2066.1",
       "installedSnapshots": [{"name": "v3", "acronym": "V3", "active": True, "activeSince": "2026-01-01T00:00:00Z",
                               "ID": "2064.3"}]}


@pytest.fixture
def fake(monkeypatch):
    global BASE
    state = FakeBaw()

    class Handler(BaseHTTPRequestHandler):
        def _go(self):
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n).decode() if n else ""
            form, body = {}, None
            if raw and "json" in (self.headers.get("Content-Type") or ""):
                body = json.loads(raw)
            elif raw:
                form = {k: v[0] for k, v in parse_qs(raw).items()}
            query = {k: v[0] for k, v in parse_qs(u.query).items()}
            code, payload = state.handle(self.command, u.path, query, form, body, dict(self.headers))
            data = b"" if payload is None else json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_PUT = do_POST = do_DELETE = _go

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    BASE = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    yield state
    srv.shutdown()


def env(**extra):
    return {"baw": {"base_url": BASE + "/rest/bpm/wle/v1", "username": "deadmin", "password": "pw", **extra}}


def run(e, flow=FLOW, name="onboard", **inputs):
    prog = coco.compile(flow, f"{name}.coco", name=name)
    return prog.run(name, {"name": "Ada", "task_id": "53", "user": "vivek", **inputs}, env=e)


def test_start_read_get_and_assign(fake):
    res = run(env())
    assert res.ok, res.error
    assert res.output["result"] == {"status": "end", "values": {"requisition": {"name": "Ada"}}, "before": "HR Team",
                          "after": "vivek"}
    start = next(r for r in fake.requests if r[2].get("action") == "start")
    assert start[1] == "/rest/bpm/wle/v1/service/HR@Create%20Requisition"
    assert json.loads(start[2]["params"]) == {"name": "Ada", "count": 2}
    assert "Content-Type" not in start[4]  # parameters in the query string, no form body
    assert start[4]["Origin"] == BASE and start[4]["Referer"] == BASE + "/"
    assert base64.b64decode(start[4]["Authorization"].split()[1]).decode() == "deadmin:pw"
    assert start[4]["BPMCSRFToken"] == "tok1" and fake.tokens == 4  # one login per step call
    get = next(r for r in fake.requests if r[2].get("action") == "getData")
    assert get[2]["field"] == "requisition"
    put = next(r for r in fake.requests if r[0] == "PUT")
    assert put[2] == {"action": "assign", "parts": "all", "toUser": "vivek"}
    assert any(e.type == "log" and "assigned task 53 (toUser vivek): now vivek" in e.payload["message"]
               for e in res.events)


def test_expired_csrf_token_is_renewed(fake):
    fake.expire_once = True
    res = run(env(), flow=FLOW.replace('    values = baw.get_service_data(run["key"], "requisition")\n', '    values = {}\n'))
    assert res.ok, res.error
    assert any(e.type == "log" and "getting a new one" in e.payload["message"] for e in res.events)


def test_assign_needs_exactly_one_target(fake):
    flow = ('from coco import flow\nfrom recipes import baw\n\n@flow\ndef f(task_id: str) -> dict:\n'
            '    t = baw.assign_task(task_id, to_user="a", to_me=True)\n    return t\n')
    res = coco.compile(flow, "f.coco", name="f").run("f", {"task_id": "53"}, env=env())
    assert res.status == "failed" and "set exactly one of" in res.error["message"]
    flow2 = flow.replace('to_user="a", to_me=True', "back=True")
    res = coco.compile(flow2, "f.coco", name="f").run("f", {"task_id": "53"}, env=env())
    assert res.ok and res.output["result"]["assigned_to"] == "HR Team"


def test_errors_are_clear(fake):
    res = run({})
    assert "this run has no environment" in res.error["message"]
    res = run({"other": {"x": 1}})
    assert "no `baw` settings (its keys: other)" in res.error["message"]
    res = run({"baw": {"base_url": BASE}})
    assert "no credentials" in res.error["message"]
    res = run(env(), flow=FLOW.replace("HR@Create Requisition", "HR@Nope"))
    assert "404" in res.error["message"] and "CWTBG0019E Service HR@Nope not found" in res.error["message"]
    res = run(env(), task_id="99")
    assert "CWTBG0043E Task 99 not found" in res.error["message"]


def test_bearer_token_and_no_csrf(fake):
    fake.tokens = 0
    res = run({"baw": {"base_url": BASE, "token": "abc", "csrf": False}},
              flow=FLOW.replace("HR@", "HR@"))
    # without a CSRF token the fake server refuses, like a real CSRF-protected BAW
    assert res.status == "failed" and "CWTBG0651E" in res.error["message"]
    first = fake.requests[0]
    assert first[1].startswith("/rest/bpm/wle/v1/service/") and first[4]["Authorization"] == "Bearer abc"


def test_apps_toolkits_process_and_message(fake):
    flow = """
from coco import flow
from recipes import baw

@flow
def look(pid: str) -> dict:
    apps = baw.list_process_apps()
    kits = baw.list_toolkits()
    p = baw.get_process(pid)
    m = baw.send_message("HR", "NewHire", params={"Input": {"name": "Ada <x>", "age": 30, "remote": True}})
    return {"apps": apps, "kits": kits, "p": p, "m": m}
"""
    res = coco.compile(flow, "look.coco", name="look").run("look", {"pid": "41"}, env=env())
    assert res.ok, res.error
    out = res.output["result"]
    assert out["apps"][0] == {"acronym": "HR", "name": "Hiring", "id": "2066.1", "description": "",
                              "default_version": "Main", "snapshots": [{"name": "v3", "acronym": "V3", "id": "2064.3",
                                                                       "active": True, "active_since": "2026-01-01T00:00:00Z"}]}
    assert out["kits"][0]["acronym"] == "SYSD"
    p = out["p"]
    assert (p["state"], p["app_acronym"], p["variables"]) == ("STATE_RUNNING", "HR", {"requisition": {"name": "Ada"}})
    assert p["tasks"] == [{"task_id": "53", "name": "Approve requisition", "state": "STATE_READY", "status": "Received",
                           "assigned_to": "HR Team"}]
    assert out["m"]["sent"] is True
    sent = fake.messages[0]
    assert sent == ('<eventmsg><event processApp="HR">NewHire</event><parameters><parameter><key>Input</key><value>'
                   '<name type="String"><![CDATA[Ada <x>]]></name><age type="Integer"><![CDATA[30]]></age>'
                   '<remote type="Boolean"><![CDATA[true]]></remote></value></parameter></parameters></eventmsg>')
    from xml.dom.minidom import parseString
    assert parseString(sent).documentElement.tagName == "eventmsg"


def test_send_message_needs_an_event_or_uca(fake):
    flow = ('from coco import flow\nfrom recipes import baw\n\n@flow\ndef f() -> dict:\n'
            '    m = baw.send_message("HR")\n    return m\n')
    res = coco.compile(flow, "f.coco", name="f").run("f", {}, env=env())
    assert res.status == "failed" and "event name" in res.error["message"]


STANDARD_FLOW = """
from coco import flow
from recipes import baw

@flow
def order(number: str) -> dict:
    p = baw.start_process("OrderManagement", "ORDMAN1", {"orderNumber": number, "customer": {"name": "Ada"}})
    running = baw.list_processes(containers="ORDMAN1", states="running")
    tasks = baw.list_user_tasks(process_id=p["process_id"], size=10)
    t = tasks["tasks"][0]
    detail = baw.get_user_task(t["task_id"])
    claimed = baw.claim_user_task(t["task_id"])
    done = baw.complete_user_task(t["task_id"], {"inStock": "Yes", "price": 1000})
    inst = baw.get_process_instance(p["process_id"], with_actions=True)
    gone = baw.delete_process(p["process_id"])
    return {"p": p, "running": running["count"], "next": tasks["next"], "detail": detail, "claimed": claimed, "done": done,
            "inst": inst, "gone": gone}
"""


def test_standard_api_process_and_user_task_flow(fake):
    res = coco.compile(STANDARD_FLOW, "order.coco", name="order").run("order", {"number": "5"}, env=env())
    assert res.ok, res.error
    out = res.output["result"]
    assert out["p"]["process_id"] == "2072.3" and out["p"]["version"] == "V1"
    assert out["p"]["variables"] == {"orderNumber": "5", "customer": {"name": "Ada"}, "approved": False}
    start = next(r for r in fake.requests if r[1] == "/bpm/processes" and r[0] == "POST")
    assert start[2] == {"model": "OrderManagement", "container": "ORDMAN1", "optional_parts": "data"}
    assert start[3] == {"input": [{"name": "orderNumber", "data": "5"}, {"name": "customer", "data": {"name": "Ada"}}]}
    assert start[4]["BPMCSRFToken"].startswith("tok")
    assert out["running"] == 1 and out["next"] == "/bpm/user-tasks?offset=1"
    lst = next(r for r in fake.requests if r[1] == "/bpm/user-tasks")
    assert lst[2] == {"states": "ready", "process_id": "2072.3", "size": "10"}
    assert out["detail"]["variables"] == {"orderNumber": "5"} and out["detail"]["state"] == "ready"
    assert out["detail"]["name"] == "Check stock for 5" and out["detail"]["process_name"] == "Order 5"
    assert (out["claimed"]["state"], out["claimed"]["owner"]) == ("claimed", "deadmin")
    assert out["done"]["state"] == "completed" and out["done"]["variables"] == {"orderNumber": "5", "inStock": "Yes",
                                                                                 "price": 1000}
    complete = next(r for r in fake.requests if r[1].endswith("/complete"))
    assert complete[3] == {"output": [{"name": "inStock", "data": "Yes"}, {"name": "price", "data": 1000}]}
    assert out["inst"]["actions"] == ["suspend", "terminate"]
    assert out["gone"] == {"deleted": True, "process_id": "2072.3"} and fake.procs == {}


def test_standard_api_errors_and_fail(fake):
    flow = STANDARD_FLOW.replace('"OrderManagement"', '"Nope"')
    res = coco.compile(flow, "order.coco", name="order").run("order", {"number": "5"}, env=env())
    assert res.status == "failed" and "CWTBG0560E model Nope not found" in res.error["message"]
    flow2 = ('from coco import flow\nfrom recipes import baw\n\n@flow\ndef f() -> dict:\n'
             '    r = baw.fail_user_task("2078.3", "StockError", {"errorString": "none left"})\n    return r\n')
    res = coco.compile(flow2, "f.coco", name="f").run("f", {}, env=env())
    assert res.ok, res.error
    assert fake.failed == [{"code": "StockError", "data": '{"errorString": "none left"}'}]


def test_zen_api_key_and_clear_401(fake):
    res = run({"baw": {"base_url": BASE + "/", "username": "deadmin", "api_key": "k3y"}})
    assert res.ok, res.error
    auth = fake.requests[0][4]["Authorization"]
    assert auth.startswith("ZenApiKey ") and base64.b64decode(auth.split()[1]).decode() == "deadmin:k3y"
    res = run({"baw": {"base_url": BASE, "token": "iam-token"}})
    assert res.status == "failed"
    msg = res.error["message"]
    assert "401" in msg and "did not accept the bearer `token`" in msg and "`username` + `api_key`" in msg
    res = run({"baw": {"base_url": BASE, "api_key": "k3y"}})
    assert "`api_key` needs `username` too" in res.error["message"]
    res = run({"baw": {"base_url": BASE, "token": "Bearer abc"}})
    assert "the token alone" in res.error["message"]


def test_csrf_filter_block_is_explained(fake):
    res = run(env(referer=False, form_body=True))
    assert res.status == "failed"
    msg = res.error["message"]
    assert "403: BAW's CSRF filter blocked the request" in msg and "BPMCSRFToken yes, Origin none" in msg
    res = run(env(form_body=True))  # a form body is fine with a same-origin Origin header
    assert res.ok, res.error


def test_requests_and_responses_are_recorded_without_secrets(fake):
    res = run({"baw": {"base_url": BASE, "username": "deadmin", "api_key": "sup3r-secret-key"}})
    assert res.ok, res.error
    http = [e for e in res.events if e.type == "http"]
    login = next(e.payload for e in http if e.payload["url"].endswith("/bpm/system/login"))
    assert login["status"] == 200 and '"csrf_token": "***"' in login["response_body"]["text"]
    start = next(e for e in http if "action=start" in e.payload["url"])
    assert start.path == "onboard/baw.start_service" and start.step == "baw.start_service"
    assert start.payload["request_headers"]["Authorization"] == "ZenApiKey ***"
    assert start.payload["request_headers"]["BPMCSRFToken"] == "***"
    assert '"serviceStatus": "end"' in start.payload["response_body"]["text"]
    stored = json.dumps([e.payload for e in http])
    assert "sup3r-secret-key" not in stored and "tok1" not in stored
    assert base64.b64encode(b"deadmin:sup3r-secret-key").decode() not in stored
