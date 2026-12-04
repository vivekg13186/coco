import textwrap

import coco

RECIPE = '''"""Greeting helpers."""
from coco import step, log

class Card:
    to: str

@step
def greet(name: str, punct: str = "!") -> {"text": str, "card": Card}:
    """Say hello."""
    log("greeting", name)
    return {"text": "Hello " + name + punct, "card": Card(to=name)}
'''


def test_recipe_import_and_run(tmp_path, monkeypatch):
    (tmp_path / "greetings.py").write_text(RECIPE)
    (tmp_path / "_private.py").write_text(RECIPE)
    monkeypatch.setenv("COCO_RECIPES", str(tmp_path))
    assert "greetings" in [r.name for r in coco.list_recipes()] and "_private" not in [r.name for r in coco.list_recipes()]
    assert coco.find_recipe("greetings").doc == "Greeting helpers."
    src = textwrap.dedent('''
    from coco import flow
    from recipes import greetings as g

    @flow
    def main(name: str) -> {"text": str, "to": str}:
        text, card = g.greet(name)
        return {"text": text, "to": card.to}
    ''')
    assert coco.check(src) == []
    res = coco.compile(src, name="main").run("main", {"name": "Ada"})
    assert res.ok, res.error
    assert res.output == {"text": "Hello Ada!", "to": "Ada"}
    assert any(e.type == "step.started" and e.step == "g.greet" for e in res.events)
    sym = coco.symbols(src)
    imp = sym["imports"][0]
    assert imp["kind"] == "recipe" and imp["alias"] == "g" and imp["steps"][0]["doc"] == "Say hello."


def test_recipe_errors(tmp_path, monkeypatch):
    (tmp_path / "broken.py").write_text("from coco import flow\n@flow\ndef f() -> int:\n    pass\n")
    monkeypatch.setenv("COCO_RECIPES", str(tmp_path))
    codes = [d.code for d in coco.check("from recipes import nope\nfrom recipes import broken\nimport recipes.broken\n")]
    assert codes == ["E237", "E232", "E237"]


def test_builtin_confluence_recipe_is_found():
    r = coco.find_recipe("confluence")
    assert r is not None and "Confluence" in r.doc


def test_recipe_icon_and_colour_are_read_without_running(tmp_path, monkeypatch):
    (tmp_path / "shiny.py").write_text('from coco import step\n\nICON = "pi pi-star"\nCOLOR = "#abc"\n\n\n'
                                       '@step\ndef go() -> str:\n    return "x"\n')
    (tmp_path / "plain.py").write_text('from coco import step\n\nCOLOR = "red; x"\n\n\n@step\ndef go() -> str:\n'
                                       '    return "x"\n')
    monkeypatch.setenv("COCO_RECIPES", str(tmp_path))
    from coco import find_recipe
    assert find_recipe("shiny").meta == {"icon": "pi pi-star", "color": "#abc"}
    assert find_recipe("plain").meta == {"icon": "", "color": ""}
    from coco.visual import flow_to_tree
    t = flow_to_tree('from coco import flow\nfrom recipes import shiny\n\n\n@flow\ndef f():\n    x = shiny.go()\n')
    assert t["catalog"]["shiny.go"]["icon"] == "pi pi-star" and t["catalog"]["shiny.go"]["recipe"] == "shiny"


def test_calls_on_a_recipe_that_did_not_load_say_why(tmp_path, monkeypatch):
    (tmp_path / "needs.py").write_text("import not_installed_pkg\nfrom coco import step\n\n\n@step\n"
                                       "def go() -> str:\n    return 'x'\n")
    monkeypatch.setenv("COCO_RECIPES", str(tmp_path))
    src = ("from coco import flow\nfrom recipes import needs\n\n\n@flow\ndef f() -> dict:\n"
           "    r = needs.go()\n    needs.go()\n    return {'r': r}\n")
    diags = coco.check(src)
    assert [d.code for d in diags] == ["E232", "E238", "E238"]
    assert "line 1: no workflow or Python module named `not_installed_pkg`" in diags[0].message
    assert diags[1].message == ("`needs.go` is unknown because recipe `needs` could not be imported "
                                "(see the error on line 2)")
