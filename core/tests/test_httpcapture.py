"""The HTTP inspector: requests made by steps become `http` events, with secrets masked."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import coco
from coco.httpcapture import describe_body, mask_url


class Handler(BaseHTTPRequestHandler):
    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        if self.path.startswith("/img"):
            body, ctype, code = b"\x89PNG\r\n" + bytes(200), "image/png", 200
        elif self.path.startswith("/missing"):
            body, ctype, code = json.dumps({"message": "nope"}).encode(), "application/json", 404
        else:
            body = json.dumps({"ok": True, "token": "s3cr3t-token", "items": [1, 2]}).encode()
            ctype, code = "application/json", 200
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "SESSION=abc123")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _go

    def log_message(self, *a):
        pass


@pytest.fixture
def server(monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


SRC = '''
import requests
from coco import step, flow

@step
def call(base: str) -> dict:
    r = requests.post(base + "/api?q=1&api_key=k3y", json={"name": "Ada", "password": "pw"},
                      headers={"Authorization": "Bearer abc.def", "X-Trace": "t1"})
    requests.get(base + "/img.png")
    m = requests.get(base + "/missing")
    try:
        requests.get("http://127.0.0.1:1/down", timeout=0.5)
    except requests.RequestException:
        pass
    return {"ok": r.json()["ok"], "missing": m.status_code}

@flow
def main(base: str) -> dict:
    out = call(base)
    return out
'''


def test_step_requests_become_http_events(server):
    res = coco.compile(SRC, name="w").run("main", {"base": server})
    assert res.ok, res.error
    http = [e for e in res.events if e.type == "http"]
    assert len(http) == 4
    assert all(e.path == "main/call" and e.step == "call" for e in http)
    post = http[0].payload
    assert post["method"] == "POST" and post["status"] == 200 and post["reason"] == "OK"
    assert post["url"] == f"{server}/api?q=1&api_key=***"
    assert post["request_headers"]["Authorization"] == "Bearer ***"
    assert post["request_headers"]["X-Trace"] == "t1"
    assert json.loads(post["request_body"]["text"]) == {"name": "Ada", "password": "***"}
    assert json.loads(post["response_body"]["text"]) == {"ok": True, "token": "***", "items": [1, 2]}
    assert post["response_headers"]["Set-Cookie"] == "***"
    assert isinstance(post["duration_ms"], int)
    img = http[1].payload
    assert img["response_body"] == {"note": "image/png body", "size": 206}
    assert http[2].payload["status"] == 404
    down = http[3].payload
    assert "status" not in down and down["error"].startswith("ConnectionError")
    stored = json.dumps([e.payload for e in http])
    assert "s3cr3t-token" not in stored and "abc.def" not in stored and "k3y" not in stored and "abc123" not in stored


def test_capture_can_be_turned_off(server, monkeypatch):
    monkeypatch.setenv("COCO_HTTP_CAPTURE", "0")
    res = coco.compile(SRC, name="w").run("main", {"base": server})
    assert res.ok and not [e for e in res.events if e.type == "http"]


def test_body_limits_and_urls(monkeypatch):
    big = json.dumps({"x": "y" * 100})
    out = describe_body(big, "application/json", 50)
    assert out["truncated"] and len(out["text"]) == 50 and out["size"] == len(big)
    assert mask_url("https://u:p@h/x?token=a&author=b") == "https://h/x?token=***&author=b"
    assert describe_body("a=1&password=2", "application/x-www-form-urlencoded", 100)["text"] == "a=1&password=***"
