"""Recipes: ready-made steps that any workflow can use, kept as workflow files in recipe folders.

    from recipes import confluence

    @flow
    def publish(html: str) -> dict:
        page = confluence.update_page("Release notes", "ENG", html)
        return page

A recipe is a `<name>.py` (or `.coco`) workflow file. Recipe folders, searched in this order (the first
match wins, so your own recipes can replace a built-in one):

1. the folders in `COCO_RECIPES` (separated by `:`, or `;` on Windows)
2. `~/.coco/recipes`
3. the `recipes/` folder of the Coco repository (the built-in recipes)

A recipe may set `ICON = "pi pi-file-pdf"` (a PrimeIcons class) and `COLOR = "#e5322d"` at the top level;
the visual builder shows them on its cards. Both are read from the file without running it.
"""
from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
EXTENSIONS = (".py", ".coco")


@dataclass
class Recipe:
    name: str
    path: Path

    @property
    def source(self) -> str:
        return self.path.read_text(encoding="utf-8")

    @property
    def doc(self) -> str:
        try:
            return ast.get_docstring(ast.parse(self.source)) or ""
        except SyntaxError:
            return ""


    @property
    def meta(self) -> dict[str, str]:
        """`ICON` and `COLOR` string constants at the top level of the file, as {"icon", "color"}."""
        out = {"icon": "", "color": ""}
        try:
            tree = ast.parse(self.source)
        except SyntaxError:
            return out
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                    and node.targets[0].id in ("ICON", "COLOR") and isinstance(node.value, ast.Constant) \
                    and isinstance(node.value.value, str):
                value = node.value.value.strip()
                if node.targets[0].id == "COLOR" and not COLOR_RE.match(value):
                    continue
                out[node.targets[0].id.lower()] = value
        return out


COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3})?$")


def builtin_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "recipes"


def recipe_dirs() -> list[Path]:
    dirs = [Path(p).expanduser() for p in os.environ.get("COCO_RECIPES", "").split(os.pathsep) if p.strip()]
    dirs += [Path.home() / ".coco" / "recipes", builtin_dir()]
    out: list[Path] = []
    for d in dirs:
        if d.is_dir() and d.resolve() not in [o.resolve() for o in out]:
            out.append(d)
    return out


def find_recipe(name: str) -> Recipe | None:
    if not NAME_RE.match(name) or name.startswith("_"):
        return None
    for d in recipe_dirs():
        for ext in EXTENSIONS:
            p = d / f"{name}{ext}"
            if p.is_file():
                return Recipe(name, p)
    return None


def list_recipes() -> list[Recipe]:
    seen: dict[str, Recipe] = {}
    for d in recipe_dirs():
        for p in sorted(d.iterdir()):
            if p.suffix in EXTENSIONS and p.is_file() and NAME_RE.match(p.stem) and not p.stem.startswith(("_", "test")):
                seen.setdefault(p.stem, Recipe(p.stem, p))
    return sorted(seen.values(), key=lambda r: r.name)
