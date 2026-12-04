"""POST /flows/visual and /flows/code: the visual builder's conversions."""
import pytest
from fastapi.testclient import TestClient

from coco_server import Settings, create_app

API = "/api/v1"
LIB = '''from coco import step


@step
def double(n: int) -> int:
    return n * 2
'''
SRC = '''from coco import step, flow, log


@step
def add(a: int, b: int = 1) -> {"sum": int}:
    return {"sum": a + b}


@flow
def main(x: int = 2) -> int:
    r = add(x, b=3)
    log("sum", r["sum"])
    return r["sum"]
'''


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(Settings(db_path=str(tmp_path / "c.db"), api_token=None))) as c:
        yield c


def test_visual_returns_tree_catalog_and_diagnostics(client):
    r = client.post(f"{API}/flows/visual", json={"source": SRC, "name": "demo"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_valid"] and body["flows"] == [{"name": "main", "line": 10}]
    assert [b["kind"] for b in body["flow"]["body"]] == ["call", "log", "return"]
    assert body["catalog"]["add"]["outputs"] == [{"name": "sum", "type": "int"}]
    assert client.post(f"{API}/flows/visual", json={"source": SRC, "flow": "nope"}).status_code == 404


def test_code_round_trip_and_workflow_import(client):
    assert client.post(f"{API}/workflows", json={"source": LIB, "name": "mathlib"}).status_code == 201
    tree = client.post(f"{API}/flows/visual", json={"source": SRC, "name": "demo"}).json()["flow"]
    tree["body"].insert(0, {"id": "n", "kind": "call", "target": ["d"], "callee": "mathlib.double",
                            "args": {"n": {"expr": "x"}}})
    r = client.post(f"{API}/flows/code", json={"source": SRC, "tree": tree, "name": "demo"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["is_valid"], out["diagnostics"]
    assert "import mathlib\n" in out["source"] and "    d = mathlib.double(x)\n" in out["source"]
    # unchanged tree -> unchanged source
    same = client.post(f"{API}/flows/code", json={"source": SRC, "tree": tree | {"body": tree["body"][1:]},
                                                  "name": "demo"}).json()
    assert same["source"] == SRC


def test_code_rejects_bad_expressions_with_the_card_id(client):
    tree = client.post(f"{API}/flows/visual", json={"source": SRC}).json()["flow"]
    tree["body"][1]["args"] = [{"expr": "r[", "id": "x"}]
    r = client.post(f"{API}/flows/code", json={"source": SRC, "tree": tree})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "invalid_expression" and err["details"]["block"] == tree["body"][1]["id"]
