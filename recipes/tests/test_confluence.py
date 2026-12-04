"""The Confluence recipe against a small fake Confluence (Cloud v2 and Server v1 endpoints)."""
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

import coco

FLOW = '''
from coco import flow
from recipes import confluence

@flow
def publish(title: str, space: str, html: str, create: bool = False) -> dict:
    page = confluence.update_page(title, space, html, create_if_missing=create, message="by coco")
    return page
'''


class FakeConfluence:
    def __init__(self):
        self.pages = {"100": {"id": "100", "title": "Release notes", "space": "ENG", "body": "<p>old</p>",
                              "version": 4}}
        self.requests: list[tuple[str, str, dict | None, dict]] = []
        self.conflict_once = False
        self.next_id = 200

    def page_v2(self, p):
        return {"id": p["id"], "title": p["title"], "spaceId": "9" if p["space"] == "ENG" else "8",
                "version": {"number": p["version"]}, "_links": {"webui": f"/spaces/{p['space']}/pages/{p['id']}",
                                                                 "base": FAKE_BASE + "/wiki"}}

    def page_v1(self, p):
        return {"id": p["id"], "type": "page", "title": p["title"], "version": {"number": p["version"]},
                "_links": {"webui": f"/display/{p['space']}/{p['title'].replace(' ', '+')}", "base": FAKE_BASE}}

    def handle(self, method, path, query, body, headers):
        self.requests.append((method, path, body, headers))
        q = {k: v[0] for k, v in query.items()}
        spaces = {"ENG": "9", "OPS": "8"}
        if path == "/wiki/api/v2/spaces":
            key = q.get("keys")
            return 200, {"results": [{"id": spaces[key], "key": key}] if key in spaces else []}
        if path == "/wiki/api/v2/pages" and method == "GET":
            sid = q.get("space-id")
            found = [self.page_v2(p) for p in self.pages.values() if spaces.get(p["space"]) == sid and p["title"] == q.get("title")]
            return 200, {"results": found}
        if path == "/wiki/api/v2/pages" and method == "POST":
            key = next(k for k, v in spaces.items() if v == body["spaceId"])
            return 200, self.page_v2(self._create(key, body["title"], body["body"]["value"]))
        if path.startswith("/wiki/api/v2/pages/"):
            p = self.pages[path.rsplit("/", 1)[1]]
            if method == "GET":
                return 200, self.page_v2(p)
            return self._update(p, body["title"], body["body"]["value"], body["version"]["number"], self.page_v2)
        if path == "/rest/api/content" and method == "GET":
            found = [self.page_v1(p) for p in self.pages.values() if p["space"] == q.get("spaceKey") and p["title"] == q.get("title")]
            return 200, {"results": found, "size": len(found)}
        if path == "/rest/api/content" and method == "POST":
            return 200, self.page_v1(self._create(body["space"]["key"], body["title"], body["body"]["storage"]["value"]))
        if path.startswith("/rest/api/content/") and method == "PUT":
            p = self.pages[path.rsplit("/", 1)[1]]
            return self._update(p, body["title"], body["body"]["storage"]["value"], body["version"]["number"], self.page_v1)
        return 404, {"message": f"no route {method} {path}"}

    def _create(self, space, title, html):
        self.next_id += 1
        p = {"id": str(self.next_id), "title": title, "space": space, "body": html, "version": 1}
        self.pages[p["id"]] = p
        return p

    def _update(self, p, title, html, number, render):
        if self.conflict_once:
            self.conflict_once = False
            p["version"] += 1  # someone else saved in between
            return 409, {"message": "Version must be incremented on update. Current version is: %d" % p["version"]}
        if number != p["version"] + 1:
            return 409, {"message": "Version must be incremented on update"}
        p.update(title=title, body=html, version=number)
        return 200, render(p)


FAKE_BASE = ""


@pytest.fixture
def fake(monkeypatch):
    global FAKE_BASE
    state = FakeConfluence()

    class Handler(BaseHTTPRequestHandler):
        def _go(self):
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            code, payload = state.handle(self.command, u.path, parse_qs(u.query), body, dict(self.headers))
            data = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_PUT = do_POST = _go

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    FAKE_BASE = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    yield state
    srv.shutdown()


def run(env, **inputs):
    prog = coco.compile(FLOW, "publish.coco", name="publish")
    return prog.run("publish", {"title": "Release notes", "space": "ENG", "html": "<h1>New</h1>", **inputs}, env=env)


def cloud_env():
    return {"confluence": {"base_url": FAKE_BASE + "/wiki", "api": "cloud", "email": "me@example.com", "token": "t0k"}}


def test_cloud_update(fake):
    res = run(cloud_env())
    assert res.ok, res.error
    assert res.output == {"result": {"id": "100", "version": 5, "url": FAKE_BASE + "/wiki/spaces/ENG/pages/100",
                                     "created": False}}
    assert fake.pages["100"]["body"] == "<h1>New</h1>" and fake.pages["100"]["version"] == 5
    put = next(r for r in fake.requests if r[0] == "PUT")
    assert put[2]["body"] == {"representation": "storage", "value": "<h1>New</h1>"}
    assert put[2]["version"] == {"number": 5, "message": "by coco"}
    auth = put[3]["Authorization"]
    assert base64.b64decode(auth.split()[1]).decode() == "me@example.com:t0k"
    assert any(e.type == "log" and "updated page 100 to version 5" in e.payload["message"] for e in res.events)


def test_server_update_with_bearer_token(fake):
    res = run({"confluence": {"base_url": FAKE_BASE, "token": "pat"}})
    assert res.ok, res.error
    assert res.output["result"]["version"] == 5 and res.output["result"]["url"].endswith("/display/ENG/Release+notes")
    put = next(r for r in fake.requests if r[0] == "PUT")
    assert put[1] == "/rest/api/content/100" and put[3]["Authorization"] == "Bearer pat"
    assert put[2]["body"]["storage"] == {"value": "<h1>New</h1>", "representation": "storage"}


def test_missing_page_fails_or_is_created(fake):
    res = run(cloud_env(), title="Brand new")
    assert res.status == "failed" and "no page titled `Brand new` in space `ENG`" in res.error["message"]
    res = run(cloud_env(), title="Brand new", create=True)
    assert res.ok and res.output["result"]["created"] is True and res.output["result"]["version"] == 1
    res = run({"confluence": {"base_url": FAKE_BASE, "username": "u", "password": "p"}}, title="DC new", create=True)
    assert res.ok and fake.pages[res.output["result"]["id"]]["title"] == "DC new"


def test_version_conflict_is_retried(fake):
    fake.conflict_once = True
    res = run(cloud_env())
    assert res.ok, res.error
    assert res.output["result"]["version"] == 6
    assert any(e.type == "log" and "version conflict" in e.payload["message"] for e in res.events)


def test_errors_are_clear(fake):
    res = run({})
    assert "this run has no environment" in res.error["message"]
    res = run(cloud_env(), space="NOPE")
    assert "no space with key `NOPE`" in res.error["message"]
    res = run({"confluence": {"base_url": FAKE_BASE}})
    assert "no credentials" in res.error["message"]
    res = run(cloud_env(), title=" ")
    assert "title is empty" in res.error["message"]
