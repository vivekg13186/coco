"""Flow code <-> visual builder card tree."""
import ast

import pytest

import coco
from coco.visual import VisualError, flow_to_tree, tree_to_code

SRC = '''"""Demo."""
from coco import step, flow, log, env
from recipes import pdf


@step
def fetch(url: str, retries: int = 3) -> {"status": int, "body": str}:
    """Get a page."""
    return {"status": 200, "body": "x"}


class Helper:  # untouched
    pass


@flow
def main(url: str, limit: int = 5) -> dict:
    """Fetch and report."""
    # get it
    res = fetch(url, retries=2)  # call it
    if res["status"] == 200:
        log("ok", res["body"])
    elif res["status"] > 500:
        # server
        log("bad")
    else:
        pass
    total = 0
    for i, item in enumerate([1, 2]):
        total += item
        if i > limit:
            break
    out = pdf.merge(["a.pdf", "b.pdf"], output="out.pdf")
    return {"total": total, "out": out}


@flow
def other():
    main("u")
'''


def kinds(blocks):
    return [b["kind"] for b in blocks]


def test_reads_cards():
    t = flow_to_tree(SRC)
    assert [f["name"] for f in t["flows"]] == ["main", "other"]
    f = t["flow"]
    assert f["name"] == "main" and f["doc"] == "Fetch and report." and f["returns"] == "dict"
    assert f["params"] == [{"name": "url", "type": "str"}, {"name": "limit", "type": "int", "default": "5"}]
    assert kinds(f["body"]) == ["comment", "call", "if", "set", "for", "call", "return"]
    call = f["body"][1]
    assert call["callee"] == "fetch" and call["target"] == ["res"] and call["note"] == "call it"
    assert call["args"] == {"url": {"expr": "url"}, "retries": {"expr": "2", "literal": 2}}
    cond = f["body"][2]
    assert len(cond["branches"]) == 2 and kinds(cond["else"]) == ["pass"]
    assert cond["branches"][0]["test"]["compare"] == {"left": 'res["status"]', "op": "==", "right": "200"}
    assert kinds(cond["branches"][1]["body"]) == ["comment", "log"]
    loop = f["body"][4]
    assert loop["target"] == "i, item" and kinds(loop["body"]) == ["set", "if"]
    assert loop["body"][0]["op"] == "+="
    assert f["body"][5]["callee"] == "pdf.merge"
    assert f["body"][6]["mode"] == "dict" and [i["key"] for i in f["body"][6]["items"]] == ["total", "out"]
    # the catalog has local steps and imported recipe steps with signatures
    assert t["catalog"]["fetch"]["outputs"][0]["name"] == "status"
    assert t["catalog"]["pdf.merge"]["source"] == "recipe"


def test_round_trip_is_exact():
    t = flow_to_tree(SRC, "main")
    assert tree_to_code(SRC, t["flow"]) == SRC
    t2 = flow_to_tree(SRC, "other")
    assert tree_to_code(SRC, t2["flow"]) == SRC


def test_positional_arguments_get_names():
    src = SRC.replace("fetch(url, retries=2)", "fetch(url, 2)")
    call = flow_to_tree(src)["flow"]["body"][1]
    assert call["args"]["retries"]["literal"] == 2
    # optional parameters are written as keywords
    assert "fetch(url, retries=2)" in tree_to_code(src, flow_to_tree(src)["flow"])


def test_edit_only_touches_the_flow():
    f = flow_to_tree(SRC)["flow"]
    f["body"].insert(0, {"id": "n1", "kind": "log", "func": "info", "args": [{"literal": 'say "hi"'}]})
    f["body"][2]["args"]["retries"] = {"literal": 5}
    out = tree_to_code(SRC, f)
    assert 'info("say \\"hi\\"")' in out
    assert "res = fetch(url, retries=5)  # call it" in out
    before, after = SRC.split("@flow\ndef main")[0], out.split("@flow\ndef main")[0]
    assert before == after
    assert out.endswith(SRC.split("    return {\"total\": total, \"out\": out}\n")[1])
    assert coco.check(out, name="workflow") == []


def test_new_flow_adds_recipe_import_and_coco_import():
    src = 'from coco import step\n\n\n@step\ndef hello(name: str) -> str:\n    return name\n'
    tree = {"name": "compress_all", "params": [{"name": "folder", "type": "str"}], "returns": None,
            "body": [{"id": "a", "kind": "call", "target": ["meta"], "callee": "pdf.info",
                      "args": {"file": {"expr": "folder"}}},
                     {"id": "b", "kind": "call", "target": ["greeting"], "callee": "hello",
                      "args": {"name": {"literal": "Ada"}}},
                     {"id": "c", "kind": "return", "mode": "value", "value": {"expr": "greeting"}}]}
    out = tree_to_code(src, tree)
    assert out.startswith("from coco import step, flow\nfrom recipes import pdf\n")
    assert "@flow\ndef compress_all(folder: str):\n    meta = pdf.info(folder)\n" in out
    assert 'greeting = hello("Ada")' in out
    assert [d for d in coco.check(out) if d.severity == "error"] == []


def test_new_python_step_stub():
    tree = {"name": "go", "params": [], "body": [{"id": "a", "kind": "call", "target": ["x"], "callee": "shout",
                                                   "args": {"text": {"literal": "hi"}}}]}
    out = tree_to_code("from coco import flow\n", tree,
                       add_steps=[{"name": "shout", "params": [{"name": "text", "type": "str"}], "returns": "str"}])
    assert "from coco import flow, step" in out
    assert '@step\ndef shout(text: str) -> str:' in out
    assert out.index("def shout") < out.index("def go")
    assert 'x = shout("hi")' in out
    ast.parse(out)


def test_rename_flow():
    f = flow_to_tree(SRC, "other")["flow"]
    f["name"] = "second"
    out = tree_to_code(SRC, f, original="other")
    assert "def second():" in out and "def other" not in out
    f["name"] = "fetch"
    with pytest.raises(VisualError) as e:
        tree_to_code(SRC, f, original="other")
    assert e.value.code == "name_taken"


def test_invalid_expression_names_the_card():
    f = flow_to_tree(SRC)["flow"]
    f["body"][3]["value"] = {"expr": "1 +"}
    with pytest.raises(VisualError) as e:
        tree_to_code(SRC, f)
    assert e.value.code == "invalid_expression" and e.value.block == f["body"][3]["id"]


def test_unsupported_statements_stay_as_code():
    src = ("from coco import flow, log\n\n\n@flow\ndef f(items: list):\n    while True:\n        break  # stop\n"
           "    for x in items:\n        log(x)\n    else:\n        log('done')\n")
    body = flow_to_tree(src)["flow"]["body"]
    assert kinds(body) == ["code", "code"]
    assert body[0]["code"] == "while True:\n    break  # stop"
    assert tree_to_code(src, flow_to_tree(src)["flow"]) == src


def test_empty_bodies_get_pass_and_syntax_errors_are_reported():
    out = tree_to_code("from coco import flow\n", {"name": "empty", "params": [], "body": [
        {"id": "i", "kind": "if", "branches": [{"test": {"expr": "True"}, "body": []}], "else": None}]})
    assert "    if True:\n        pass\n" in out
    t = flow_to_tree("def (:\n")
    assert t["flow"] is None and t["error"] == "syntax"
    with pytest.raises(VisualError):
        tree_to_code("def (:\n", {"name": "x", "body": []})


def test_parallel_loops_round_trip():
    src = ("from coco import step, flow\n\n\n@step\ndef work(n: int) -> int:\n    return n\n\n\n@flow\n"
           "def main(items: list) -> dict:\n    for x in parallel(items, workers=3):\n        r = work(x)\n"
           "    for y in parallel(items):\n        s = work(y)\n    return {\"r\": r, \"s\": s}\n")
    f = flow_to_tree(src)["flow"]
    a, b = f["body"][0], f["body"][1]
    assert (a["parallel"], a["iter"], a["workers"]) == (True, "items", "3")
    assert b["parallel"] is True and "workers" not in b
    assert tree_to_code(src, f) == src
    a["workers"] = ""
    b["parallel"] = False
    out = tree_to_code(src, f)
    assert "for x in parallel(items):" in out and "for y in items:" in out
