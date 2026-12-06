"""The files recipe: read and write text, lines and JSON, list folders."""
import json

import coco

FLOW = '''
from coco import flow
from recipes import files

@flow
def go() -> dict:
    files.write_text("notes/a.md", "# A\\nfirst")
    files.write_text("notes/b.txt", "bee")
    files.append_text("notes/log.txt", "one")
    files.append_text("notes/log.txt", "two")
    files.write_lines("notes/sub/list.txt", ["x", 2, None])
    files.write_json("data/out.json", {"n": 1, "names": ["Ada"]})
    files.make_dir("empty")
    a = files.read_text("notes/a.md")
    lines = files.read_lines("notes/log.txt")
    data = files.read_json("data/out.json")
    md = files.list_dir("notes", "*.md,*.txt")
    deep = files.list_dir("notes", "*.txt", True)
    dirs = files.list_dir(".", "*", False, "dirs")
    there = files.path_info("notes/a.md")
    gone = files.path_info("nope.txt")
    joined = files.join_path("notes", "c.txt")
    return {"a": a["text"], "lines": lines["lines"], "data": data, "md": md["files"],
            "deep": deep["files"], "dirs": dirs["files"], "there": there, "gone": gone["exists"], "joined": joined}
'''


def run(src, tmp_path, **cfg):
    return coco.compile(src, "f.coco", name="f").run(next(iter(_flows(src))), {},
                                                      env={"files": {"base_dir": str(tmp_path), **cfg}})


def _flows(src):
    import re
    return re.findall(r"@flow\ndef (\w+)", src)


def test_read_write_and_list(tmp_path):
    res = run(FLOW, tmp_path)
    assert res.ok, res.error
    out = res.output["result"]
    assert out["a"] == "# A\nfirst"
    assert out["lines"] == ["one", "two"]
    assert out["data"] == {"n": 1, "names": ["Ada"]}
    assert [f["name"] for f in out["md"]] == ["a.md", "b.txt", "log.txt"]
    assert [f["relative"] for f in out["deep"]] == ["b.txt", "log.txt", "sub/list.txt"]
    assert [d["name"] for d in out["dirs"]] == ["data", "empty", "notes"]
    assert out["md"][0]["size"] == 9 and out["md"][0]["path"] == str(tmp_path / "notes" / "a.md")
    assert out["there"]["exists"] and out["there"]["is_file"] and out["there"]["size"] == 9
    assert out["there"]["extension"] == ".md" and out["there"]["modified"].endswith("Z")
    assert out["gone"] is False
    assert out["joined"] == "notes/c.txt"
    assert (tmp_path / "notes/sub/list.txt").read_text() == "x\n2\n\n"
    assert json.loads((tmp_path / "data/out.json").read_text()) == {"n": 1, "names": ["Ada"]}


def one(tmp_path, body, **cfg):
    src = f"from coco import flow\nfrom recipes import files\n\n@flow\ndef f() -> dict:\n{body}\n    return {{}}\n"
    return coco.compile(src, "f.coco", name="f").run("f", {}, env={"files": {"base_dir": str(tmp_path), **cfg}})


def test_clear_errors(tmp_path):
    (tmp_path / "bad.json").write_text("{nope")
    (tmp_path / "bin.dat").write_bytes(b"\xff\xfe\x00\x81")
    (tmp_path / "keep.txt").write_text("keep")
    cases = {
        '    files.read_text("missing.txt")': "does not exist",
        '    files.read_json("bad.json")': "is not valid JSON",
        '    files.read_text("bin.dat")': "is not utf-8 text",
        '    files.write_text("keep.txt", "x", False)': "already exists",
        '    files.list_dir("keep.txt")': "is a file, not a folder",
        '    files.read_text("")': "path is empty",
    }
    for body, msg in cases.items():
        res = one(tmp_path, body)
        assert res.status == "failed" and msg in res.error["message"], (body, res.error)
    assert (tmp_path / "keep.txt").read_text() == "keep"


def test_root_keeps_steps_inside_one_folder(tmp_path):
    inside = tmp_path / "box"
    inside.mkdir()
    res = one(inside, '    files.write_text("../escape.txt", "x")', root=str(inside))
    assert res.status == "failed" and "outside the allowed folder" in res.error["message"]
    assert not (tmp_path / "escape.txt").exists()
    res = one(inside, '    files.write_text("ok/in.txt", "x")', root=str(inside))
    assert res.ok and (inside / "ok/in.txt").exists()
