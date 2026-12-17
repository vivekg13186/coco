"""The visual builder's view of a flow: flow code <-> a tree of cards.

`flow_to_tree` reads one @flow function and returns its body as JSON-friendly blocks (calls, conditions,
loops, variables, logs, returns, comments, and raw Python for anything else). `tree_to_code` writes a tree
back, replacing only that flow function; steps, classes, other flows and comments elsewhere stay as they
are. Calls to recipes or workflows that the file does not import yet get their import added.

Block kinds (every block has an `id`, and may have `note`, an end-of-line comment):

    call      {target: [names], type?, callee: "step" | "alias.member", args: {param: Arg}, extra_pos: [Arg]}
    if        {branches: [{test: Test, body: [...]}], else: [...] | None}
    for       {target: "item" | "i, item", iter: "<expr>", body: [...], parallel?: true, workers?: "<expr>"}
    set       {target: "<target>", type?, op?: "+=", value: Arg}
    log       {func: "log" | "info" | ..., args: [Arg]}
    return    {mode: "dict" | "value" | "none", items?: [{key, value: Arg}], value?: Arg}
    break / continue / pass
    comment   {text}
    code      {code}            # any other Python statement, kept verbatim

Arg is `{"expr": "<python expression>"}`; reading also adds `"literal": value` when the expression is a
plain constant. When writing, a non-empty `expr` wins, else `literal` is turned into code.
Test is `{"expr": "..."}`, plus `"compare": {"left", "op", "right"}` for a single comparison; when
writing, `compare` wins.
"""
from __future__ import annotations

import ast
import io
import json
import keyword
import re
import textwrap
import tokenize
from typing import Any, Callable

from .diagnostics import Diagnostic
from .model import Module
from .parser import parse
from .recipes import find_recipe

Loader = Callable[[str], "str | None"]

LOG_FUNCS = ("log", "info", "warn", "warning", "error", "debug", "log_table", "print")
COMPARE_OPS = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
               ast.In: "in", ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not"}
INDENT = "    "
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class VisualError(Exception):
    """A tree could not be turned into code; `block` is the id of the card at fault, if any."""

    def __init__(self, code: str, message: str, block: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.block = block


# ================================================================ code -> tree
class _Comments:
    """Comment tokens by line: standalone lines and end-of-line notes."""

    def __init__(self, source: str):
        self.standalone: dict[int, str] = {}
        self.inline: dict[int, str] = {}
        lines = source.splitlines()
        try:
            for tok in tokenize.generate_tokens(io.StringIO(source).readline):
                if tok.type != tokenize.COMMENT:
                    continue
                line, col = tok.start
                text = tok.string[1:]
                text = text[1:] if text.startswith(" ") else text
                if lines[line - 1][:col].strip():
                    self.inline[line] = text
                else:
                    self.standalone[line] = text
        except (tokenize.TokenError, IndentationError, SyntaxError):
            pass

    def between(self, first: int, last: int) -> list[str]:
        """Standalone comments on lines first..last (inclusive), in order."""
        return [self.standalone[n] for n in range(first, last + 1) if n in self.standalone]


class _Reader:
    def __init__(self, source: str, catalog: dict[str, dict[str, Any]]):
        self.source = source
        self.lines = source.splitlines()
        self.comments = _Comments(source)
        self.catalog = catalog
        self.n = 0

    def _id(self) -> str:
        self.n += 1
        return f"b{self.n}"

    def seg(self, node: ast.AST) -> str:
        return ast.get_source_segment(self.source, node) or ast.unparse(node)

    def arg(self, node: ast.AST) -> dict[str, Any]:
        out: dict[str, Any] = {"expr": self.seg(node)}
        if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float, bool, type(None))):
            out["literal"] = node.value
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant) \
                and isinstance(node.operand.value, (int, float)) and not isinstance(node.operand.value, bool):
            out["literal"] = -node.operand.value
        return out

    def raw(self, node: ast.stmt) -> str:
        """The statement's full lines, dedented (keeps comments inside it)."""
        text = "\n".join(self.lines[node.lineno - 1: node.end_lineno])
        return textwrap.dedent(text)

    def callee(self, func: ast.expr) -> str | None:
        if isinstance(func, ast.Name) and func.id in self.catalog:
            return func.id
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            name = f"{func.value.id}.{func.attr}"
            if name in self.catalog:
                return name
        return None

    def body(self, stmts: list[ast.stmt], start: int, end: int, skip_doc: bool = False) -> list[dict[str, Any]]:
        """Blocks for a statement list. `start` is the first line that may hold the list's comments."""
        out: list[dict[str, Any]] = []
        prev = start
        for i, s in enumerate(stmts):
            if skip_doc and i == 0 and isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) \
                    and isinstance(s.value.value, str):
                prev = s.end_lineno + 1
                continue
            first = s.lineno
            if getattr(s, "decorator_list", None):
                first = min(d.lineno for d in s.decorator_list) - 1
            for c in self.comments.between(prev, first - 1):
                out.append({"id": self._id(), "kind": "comment", "text": c})
            out.append(self.stmt(s))
            prev = s.end_lineno + 1
        for c in self.comments.between(prev, end):
            out.append({"id": self._id(), "kind": "comment", "text": c})
        return out

    def _note(self, block: dict[str, Any], line: int) -> dict[str, Any]:
        note = self.comments.inline.get(line)
        if note is not None:
            block["note"] = note
        return block

    def stmt(self, s: ast.stmt) -> dict[str, Any]:
        b = self._stmt(s)
        if b["kind"] not in ("code", "comment"):
            # end-of-line comment: the header line for if/for, the last line otherwise
            self._note(b, s.lineno if b["kind"] in ("if", "for") else s.end_lineno)
        return b

    def _code(self, s: ast.stmt) -> dict[str, Any]:
        return {"id": self._id(), "kind": "code", "code": self.raw(s)}

    def _call(self, call: ast.Call, target: list[str], type_: str | None = None) -> dict[str, Any] | None:
        name = self.callee(call.func)
        if name is None:
            return None
        if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
            return None
        inputs = self.catalog[name].get("inputs")
        args: dict[str, Any] = {}
        extra: list[dict[str, Any]] = []
        for i, a in enumerate(call.args):
            if inputs is not None and i < len(inputs):
                args[inputs[i]["name"]] = self.arg(a)
            else:
                extra.append(self.arg(a))
        for k in call.keywords:
            args[k.arg] = self.arg(k.value)
        if inputs is not None:  # signature order, then anything else
            order = [p["name"] for p in inputs]
            args = {**{k: args[k] for k in order if k in args}, **{k: v for k, v in args.items() if k not in order}}
        b: dict[str, Any] = {"id": self._id(), "kind": "call", "target": target, "callee": name, "args": args,
                             "extra_pos": extra}
        if type_:
            b["type"] = type_
        return b

    @staticmethod
    def _targets(t: ast.expr) -> list[str] | None:
        if isinstance(t, ast.Name):
            return [t.id]
        if isinstance(t, ast.Tuple) and t.elts and all(isinstance(e, ast.Name) for e in t.elts):
            return [e.id for e in t.elts]  # type: ignore[union-attr]
        return None

    def test(self, node: ast.expr) -> dict[str, Any]:
        out: dict[str, Any] = {"expr": self.seg(node)}
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in COMPARE_OPS:
            out["compare"] = {"left": self.seg(node.left), "op": COMPARE_OPS[type(node.ops[0])],
                              "right": self.seg(node.comparators[0])}
        return out

    def _is_elif(self, node: ast.If) -> bool:
        return len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If) \
            and self.lines[node.orelse[0].lineno - 1].lstrip().startswith("elif")

    def _stmt(self, s: ast.stmt) -> dict[str, Any]:
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call):
            c = s.value
            if isinstance(c.func, ast.Name) and c.func.id in LOG_FUNCS and c.func.id not in self.catalog \
                    and not c.keywords and not any(isinstance(a, ast.Starred) for a in c.args):
                return {"id": self._id(), "kind": "log", "func": c.func.id, "args": [self.arg(a) for a in c.args]}
            return self._call(c, []) or self._code(s)
        if isinstance(s, ast.Assign) and len(s.targets) == 1:
            t = self._targets(s.targets[0])
            if t is not None and isinstance(s.value, ast.Call):
                b = self._call(s.value, t)
                if b:
                    return b
            if isinstance(s.targets[0], (ast.Name, ast.Tuple, ast.Subscript, ast.Attribute)):
                return {"id": self._id(), "kind": "set", "target": self.seg(s.targets[0]), "value": self.arg(s.value)}
            return self._code(s)
        if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.value is not None:
            type_ = self.seg(s.annotation)
            if isinstance(s.value, ast.Call):
                b = self._call(s.value, [s.target.id], type_)
                if b:
                    return b
            return {"id": self._id(), "kind": "set", "target": s.target.id, "type": type_, "value": self.arg(s.value)}
        if isinstance(s, ast.AugAssign) and isinstance(s.target, (ast.Name, ast.Subscript, ast.Attribute)):
            op = {ast.Add: "+=", ast.Sub: "-=", ast.Mult: "*=", ast.Div: "/=", ast.FloorDiv: "//=",
                  ast.Mod: "%=", ast.BitOr: "|="}.get(type(s.op))
            if op:
                return {"id": self._id(), "kind": "set", "target": self.seg(s.target), "op": op,
                        "value": self.arg(s.value)}
            return self._code(s)
        if isinstance(s, ast.If):
            return self._if(s)
        if isinstance(s, ast.For) and not s.orelse:
            it = s.iter
            block: dict[str, Any] = {"id": self._id(), "kind": "for", "target": self.seg(s.target)}
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "parallel" \
                    and 1 <= len(it.args) <= 2 and all(k.arg == "workers" for k in it.keywords) \
                    and len(it.args) + len(it.keywords) <= 2:
                block["iter"] = self.seg(it.args[0])
                block["parallel"] = True
                w = it.args[1] if len(it.args) == 2 else (it.keywords[0].value if it.keywords else None)
                if w is not None:
                    block["workers"] = self.seg(w)
            else:
                block["iter"] = self.seg(it)
            block["body"] = self.body(s.body, s.lineno + 1, s.end_lineno)
            return block
        if isinstance(s, ast.Return):
            if s.value is None:
                return {"id": self._id(), "kind": "return", "mode": "none"}
            v = s.value
            if isinstance(v, ast.Dict) and v.keys and all(isinstance(k, ast.Constant) and isinstance(k.value, str)
                                                          for k in v.keys):
                return {"id": self._id(), "kind": "return", "mode": "dict",
                        "items": [{"key": k.value, "value": self.arg(val)}  # type: ignore[union-attr]
                                  for k, val in zip(v.keys, v.values)]}
            return {"id": self._id(), "kind": "return", "mode": "value", "value": self.arg(v)}
        if isinstance(s, ast.Break):
            return {"id": self._id(), "kind": "break"}
        if isinstance(s, ast.Continue):
            return {"id": self._id(), "kind": "continue"}
        if isinstance(s, ast.Pass):
            return {"id": self._id(), "kind": "pass"}
        return self._code(s)

    def _if(self, s: ast.If) -> dict[str, Any]:
        branches = []
        node = s
        else_body: list[dict[str, Any]] | None = None
        while True:
            body_end = node.orelse[0].lineno - 1 if node.orelse else node.end_lineno
            branches.append({"test": self.test(node.test), "body": self.body(node.body, node.lineno + 1, body_end)})
            if self._is_elif(node):
                node = node.orelse[0]  # type: ignore[assignment]
                continue
            if node.orelse:
                # the `else:` line sits just before the first statement (after any comments)
                else_line = node.orelse[0].lineno - 1
                while else_line > node.body[-1].end_lineno and not self.lines[else_line - 1].lstrip().startswith("else"):
                    else_line -= 1
                else_body = self.body(node.orelse, else_line + 1, node.end_lineno)
            break
        return {"id": self._id(), "kind": "if", "branches": branches, "else": else_body}


def _catalog(mod: Module, imports: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Everything a flow can call: this file's steps and flows, and members of imported workflows/recipes."""
    from .program import _members, _sig, _doc
    cat: dict[str, dict[str, Any]] = {}
    for s in mod.steps:
        cat[s.name] = {"kind": "step", "inputs": _sig(s.params), "outputs": _sig(s.outputs), "doc": _doc(s.node),
                       "source": "workflow"}
    for f in mod.flows:
        cat[f.name] = {"kind": "flow", "inputs": _sig(f.params), "outputs": _sig(f.outputs or []), "doc": _doc(f.node),
                       "source": "workflow"}
    for alias, prog in imports.items():
        m = _members(prog)
        src = "recipe" if prog.module.filename.startswith("recipes.") else "import"
        extra: dict[str, str] = {}
        if src == "recipe":
            r = find_recipe(prog.module.name)
            if r is not None:
                extra = {"recipe": r.name, **r.meta}
        for s in m["steps"]:
            cat[f"{alias}.{s['name']}"] = {"kind": "step", **{k: s[k] for k in ("inputs", "outputs", "doc")},
                                           "source": src, **extra}
        for f in m["flows"]:
            cat[f"{alias}.{f['name']}"] = {"kind": "flow", **{k: f[k] for k in ("inputs", "outputs", "doc")},
                                           "source": src, **extra}
    return cat


def _flow_nodes(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    from .parser import _decorator_kind
    out = {}
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and any(_decorator_kind(d) == "flow" for d in n.decorator_list):
            out[n.name] = n
    return out


def _params(reader: _Reader, fn: ast.FunctionDef) -> list[dict[str, Any]]:
    a = fn.args
    pos = a.posonlyargs + a.args
    defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
    out = []
    for p, d in zip(pos, defaults):
        item: dict[str, Any] = {"name": p.arg, "type": reader.seg(p.annotation) if p.annotation else ""}
        if d is not None:
            item["default"] = reader.seg(d)
        out.append(item)
    for p, d in zip(a.kwonlyargs, a.kw_defaults):
        item = {"name": p.arg, "type": reader.seg(p.annotation) if p.annotation else ""}
        if d is not None:
            item["default"] = reader.seg(d)
        out.append(item)
    return out


def analyze(source: str, name: str | None = None, loader: Loader | None = None):
    from .program import _analyze, workflow_name
    nm = name or "workflow"
    return _analyze(source, f"{nm}.coco", loader, (), nm)


def flow_to_tree(source: str, flow: str | None = None, *, loader: Loader | None = None,
                 name: str | None = None) -> dict[str, Any]:
    """The flows in a source file, and the card tree of one of them (the first when `flow` is not given).
    `flow` is None in the result when the file has syntax errors or no flows."""
    from .program import _symbols
    a = analyze(source, name, loader)
    out: dict[str, Any] = {"flows": [], "flow": None, "catalog": {},
                           "symbols": _symbols(a.module, a.imports),
                           "diagnostics": [d.to_dict() for d in a.diagnostics], "is_valid": a.ok}
    tree = a.module.tree
    if tree is None:
        out["error"] = "syntax"
        return out
    nodes = _flow_nodes(tree)
    out["flows"] = [{"name": n, "line": fn.lineno} for n, fn in nodes.items()]
    catalog = _catalog(a.module, a.imports)
    out["catalog"] = catalog
    if not nodes:
        return out
    if flow is None:
        flow = next(iter(nodes))
    fn = nodes.get(flow)
    if fn is None:
        out["error"] = "flow_not_found"
        return out
    r = _Reader(source, catalog)
    out["flow"] = {
        "name": fn.name,
        "params": _params(r, fn),
        "returns": r.seg(fn.returns) if fn.returns is not None else None,
        "doc": ast.get_docstring(fn) or "",
        "decorator": "\n".join(r.lines[min(d.lineno for d in fn.decorator_list) - 1: fn.lineno - 1]),
        "body": r.body(fn.body, fn.lineno + 1, fn.end_lineno, skip_doc=True),
    }
    return out


# ================================================================ tree -> code
def _py_literal(v: Any) -> str:
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if v is None or isinstance(v, (bool, int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_py_literal(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{_py_literal(str(k))}: {_py_literal(x)}" for k, x in v.items()) + "}"
    raise VisualError("invalid_literal", f"cannot write {type(v).__name__} as a literal")


def _check_expr(text: str, block: str | None, what: str) -> str:
    text = text.strip()
    if not text:
        raise VisualError("invalid_expression", f"{what} is empty", block)
    for candidate in (text, f"({text})"):
        try:
            ast.parse(candidate, mode="eval")
            return candidate
        except SyntaxError:
            continue
    raise VisualError("invalid_expression", f"{what} is not a valid Python expression: {text!r}", block)


def _arg_code(arg: Any, block: str | None, what: str) -> str | None:
    """Code for an Arg, or None when it is empty (the parameter is left out)."""
    if arg is None:
        return None
    if not isinstance(arg, dict):
        return _py_literal(arg)
    expr = arg.get("expr")
    if isinstance(expr, str) and expr.strip():
        return _check_expr(expr, block, what)
    if "literal" in arg:
        return _py_literal(arg["literal"])
    return None


def _check_target(text: str, block: str | None) -> str:
    text = text.strip()
    try:
        node = ast.parse(f"{text} = None").body[0]
    except SyntaxError:
        node = None
    if not text or not isinstance(node, ast.Assign):
        raise VisualError("invalid_target", f"`{text}` cannot be assigned to", block)
    return text


def _name(text: str, block: str | None, what: str) -> str:
    if not _IDENT.match(text or "") or keyword.iskeyword(text):
        raise VisualError("invalid_name", f"{what} `{text}` is not a valid Python name", block)
    return text


class _Writer:
    def __init__(self, signatures: Callable[[str], list[dict[str, Any]] | None]):
        self.signatures = signatures
        self.callees: set[str] = set()

    def body(self, blocks: list[dict[str, Any]] | None, depth: int) -> list[str]:
        out: list[str] = []
        for b in blocks or []:
            out.extend(self.block(b, depth))
        if not any(b.get("kind") != "comment" for b in blocks or []):
            out.append(INDENT * depth + "pass")
        return out

    @staticmethod
    def _with_note(line: str, b: dict[str, Any]) -> str:
        note = b.get("note")
        if note:
            note = " ".join(str(note).splitlines())
            return f"{line}  # {note}"
        return line

    def block(self, b: dict[str, Any], depth: int) -> list[str]:
        pad = INDENT * depth
        bid = b.get("id")
        kind = b.get("kind")
        if kind == "comment":
            text = str(b.get("text", ""))
            return [pad + ("# " + ln if ln else "#") for ln in (text.splitlines() or [""])]
        if kind == "code":
            code = textwrap.dedent(str(b.get("code", ""))).strip("\n")
            if not code.strip():
                return []
            try:
                ast.parse(code)
            except SyntaxError as e:
                raise VisualError("invalid_code", f"Python code card: {e.msg} (line {e.lineno})", bid)
            return [pad + ln if ln.strip() else "" for ln in code.splitlines()]
        if kind in ("break", "continue", "pass"):
            return [self._with_note(pad + kind, b)]
        if kind == "log":
            func = _name(b.get("func") or "log", bid, "log function")
            args = [c for i, a in enumerate(b.get("args") or [])
                    if (c := _arg_code(a, bid, f"log value {i + 1}")) is not None]
            return [self._with_note(f"{pad}{func}({', '.join(args)})", b)]
        if kind == "set":
            target = _check_target(str(b.get("target", "")), bid)
            value = _arg_code(b.get("value"), bid, f"value of `{target}`")
            if value is None:
                raise VisualError("invalid_expression", f"value of `{target}` is empty", bid)
            op = b.get("op") or "="
            if op not in ("=", "+=", "-=", "*=", "/=", "//=", "%=", "|="):
                raise VisualError("invalid_operator", f"unknown operator {op!r}", bid)
            type_ = (b.get("type") or "").strip()
            if type_ and op == "=":
                _name(target, bid, "variable")
                _check_expr(type_, bid, "type")
                return [self._with_note(f"{pad}{target}: {type_} = {value}", b)]
            return [self._with_note(f"{pad}{target} {op} {value}", b)]
        if kind == "call":
            return [self._with_note(pad + self.call(b), b)]
        if kind == "return":
            mode = b.get("mode") or "none"
            if mode == "none":
                return [self._with_note(pad + "return", b)]
            if mode == "dict":
                parts = []
                for it in b.get("items") or []:
                    key = str(it.get("key", "")).strip()
                    if not key:
                        raise VisualError("invalid_name", "an output has no name", bid)
                    v = _arg_code(it.get("value"), bid, f"output `{key}`")
                    parts.append(f"{json.dumps(key, ensure_ascii=False)}: {v if v is not None else 'None'}")
                return [self._with_note(pad + "return {" + ", ".join(parts) + "}", b)]
            v = _arg_code(b.get("value"), bid, "return value")
            return [self._with_note(pad + ("return" if v is None else f"return {v}"), b)]
        if kind == "if":
            branches = b.get("branches") or []
            if not branches:
                raise VisualError("invalid_block", "a condition needs at least one branch", bid)
            out: list[str] = []
            for i, br in enumerate(branches):
                kw = "if" if i == 0 else "elif"
                line = f"{pad}{kw} {self.test(br.get('test') or {}, bid)}:"
                out.append(self._with_note(line, b) if i == 0 else line)
                out.extend(self.body(br.get("body"), depth + 1))
            if b.get("else") is not None:
                out.append(pad + "else:")
                out.extend(self.body(b.get("else"), depth + 1))
            return out
        if kind == "for":
            target = _check_target(str(b.get("target", "")), bid)
            it = _check_expr(str(b.get("iter", "")), bid, "the list to loop over")
            if b.get("parallel"):
                w = str(b.get("workers") or "").strip()
                it = f"parallel({it}, workers={_check_expr(w, bid, 'workers')})" if w else f"parallel({it})"
            return [self._with_note(f"{pad}for {target} in {it}:", b), *self.body(b.get("body"), depth + 1)]
        raise VisualError("invalid_block", f"unknown card kind {kind!r}", bid)

    def test(self, t: dict[str, Any], bid: str | None) -> str:
        cmp = t.get("compare")
        if cmp:
            op = cmp.get("op") or "=="
            if op not in COMPARE_OPS.values():
                raise VisualError("invalid_operator", f"unknown comparison {op!r}", bid)
            left = _check_expr(str(cmp.get("left", "")), bid, "left side of the condition")
            right = _check_expr(str(cmp.get("right", "")), bid, "right side of the condition")
            return f"{left} {op} {right}"
        return _check_expr(str(t.get("expr", "")), bid, "condition")

    def call(self, b: dict[str, Any]) -> str:
        bid = b.get("id")
        callee = str(b.get("callee", ""))
        parts = callee.split(".")
        if not 1 <= len(parts) <= 2:
            raise VisualError("invalid_name", f"cannot call `{callee}`", bid)
        for p in parts:
            _name(p, bid, "action")
        self.callees.add(callee)
        inputs = self.signatures(callee)
        given: dict[str, str] = {}
        for k, v in (b.get("args") or {}).items():
            code = _arg_code(v, bid, f"`{k}`")
            if code is not None:
                given[_name(k, bid, "parameter")] = code
        pos = [c for i, a in enumerate(b.get("extra_pos") or [])
               if (c := _arg_code(a, bid, f"extra value {i + 1}")) is not None]
        args: list[str] = []
        if pos:  # unknown signature: keep positional values in front
            args.extend(pos)
            args.extend(f"{k}={v}" for k, v in given.items())
        elif inputs is not None:
            positional = True
            used = set()
            for p in inputs:
                n = p["name"]
                if positional and n in given and not p.get("optional"):
                    args.append(given[n])
                    used.add(n)
                    continue
                positional = False
                if n in given:
                    args.append(f"{n}={given[n]}")
                    used.add(n)
            args.extend(f"{k}={v}" for k, v in given.items() if k not in used)
        else:
            args.extend(f"{k}={v}" for k, v in given.items())
        call = f"{callee}({', '.join(args)})"
        target = [t for t in (b.get("target") or []) if str(t).strip()]
        if not target:
            return call
        names = [_name(str(t).strip(), bid, "output variable") for t in target]
        type_ = (b.get("type") or "").strip()
        if type_ and len(names) == 1:
            _check_expr(type_, bid, "type")
            return f"{names[0]}: {type_} = {call}"
        return f"{', '.join(names)} = {call}"


def _signature_lookup(mod: Module, imports: dict[str, Any], loader: Loader | None
                      ) -> Callable[[str], list[dict[str, Any]] | None]:
    cat = _catalog(mod, imports)
    cache: dict[str, dict[str, dict[str, Any]]] = {}

    def members(alias: str) -> dict[str, dict[str, Any]]:
        if alias not in cache:
            src = None
            r = find_recipe(alias)
            if r is not None:
                src = r.source
            elif loader is not None:
                src = loader(alias)
            found: dict[str, dict[str, Any]] = {}
            if src:
                from .program import _members, compile
                try:
                    m = _members(compile(src, f"{alias}.coco", loader, name=alias))
                    found = {x["name"]: x for x in m["steps"] + m["flows"]}
                except Exception:  # noqa: BLE001 - errors are reported by the checker afterwards
                    found = {}
            cache[alias] = found
        return cache[alias]

    def lookup(callee: str) -> list[dict[str, Any]] | None:
        if callee in cat:
            return cat[callee].get("inputs")
        if "." in callee:
            alias, member = callee.split(".", 1)
            m = members(alias).get(member)
            return m.get("inputs") if m else None
        return None

    return lookup


def _bound_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for n in tree.body:
        if isinstance(n, ast.Import):
            for a in n.names:
                names.add(a.asname or a.name.split(".")[0])
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                names.add(a.asname or a.name)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
    return names


def _step_stub(spec: dict[str, Any]) -> list[str]:
    name = _name(str(spec.get("name", "")), None, "step name")
    params = []
    for p in spec.get("params") or []:
        pn = _name(str(p.get("name", "")), None, f"parameter of `{name}`")
        t = (p.get("type") or "").strip()
        params.append(f"{pn}: {_check_expr(t, None, 'type')}" if t else pn)
    ret = (spec.get("returns") or "").strip()
    head = f"def {name}({', '.join(params)})" + (f" -> {_check_expr(ret, None, 'return type')}" if ret else "") + ":"
    doc = (spec.get("doc") or "TODO: describe what this step does.").replace('"""', "'''")
    return ["@step", head, f'{INDENT}"""{doc}"""', f'{INDENT}raise NotImplementedError("write the `{name}` step")']


def _flow_lines(tree: dict[str, Any], decorator: list[str], writer: _Writer) -> list[str]:
    name = _name(str(tree.get("name", "")), None, "flow name")
    params = []
    seen_default = False
    for p in tree.get("params") or []:
        pn = _name(str(p.get("name", "")), None, "input name")
        text = pn
        t = (p.get("type") or "").strip()
        if t:
            text += f": {_check_expr(t, None, f'type of `{pn}`')}"
        d = p.get("default")
        if d is not None and str(d).strip():
            text += (" = " if t else "=") + _check_expr(str(d), None, f"default of `{pn}`")
            seen_default = True
        elif seen_default:
            raise VisualError("invalid_params", f"input `{pn}` needs a default because an earlier input has one")
        params.append(text)
    ret = (tree.get("returns") or "")
    ret = ret.strip() if isinstance(ret, str) else ""
    head = f"def {name}({', '.join(params)})" + (f" -> {_check_expr(ret, None, 'return type')}" if ret else "") + ":"
    lines = [*decorator, head]
    doc = (tree.get("doc") or "").strip()
    if doc:
        doc = doc.replace('"""', "'''")
        if "\n" in doc:
            lines.append(f'{INDENT}"""{doc.splitlines()[0]}')
            lines.extend((INDENT + ln) if ln.strip() else "" for ln in doc.splitlines()[1:])
            lines.append(f'{INDENT}"""')
        else:
            lines.append(f'{INDENT}"""{doc}"""')
    body = tree.get("body") or []
    if doc and not any(b.get("kind") != "comment" for b in body):
        lines.extend(writer.body(body, 1)[:-1] if body else [])  # docstring alone is a valid body
    else:
        lines.extend(writer.body(body, 1))
    return lines


def tree_to_code(source: str, tree: dict[str, Any], *, loader: Loader | None = None, name: str | None = None,
                 add_steps: list[dict[str, Any]] | None = None, original: str | None = None) -> str:
    """Write a flow tree back into `source`, replacing the flow named `original` (default: the tree's name)
    or appending a new flow. New Python steps in `add_steps` are added as stubs before the flow."""
    a = analyze(source, name, loader)
    mod_tree = a.module.tree
    if mod_tree is None:
        raise VisualError("syntax", "fix the syntax errors in the code before using the visual builder")
    lines = source.splitlines()
    nodes = _flow_nodes(mod_tree)
    target_name = original or tree.get("name")
    node = nodes.get(str(target_name)) if target_name else None
    new_name = str(tree.get("name", ""))
    if new_name != target_name and new_name in _bound_names(mod_tree):
        raise VisualError("name_taken", f"`{new_name}` is already used in this workflow")

    base_lookup = _signature_lookup(a.module, a.imports, loader)
    stubs = {str(sp.get("name")): [{"name": str(p.get("name"))} for p in sp.get("params") or []]
             for sp in add_steps or []}
    writer = _Writer(lambda c: stubs[c] if c in stubs else base_lookup(c))
    if node is not None:
        start = min(d.lineno for d in node.decorator_list)
        decorator = lines[start - 1: node.lineno - 1]
    else:
        decorator = ["@flow"]
    flow_lines = _flow_lines(tree, decorator, writer)

    bound = _bound_names(mod_tree)
    stub_lines: list[str] = []
    for spec in add_steps or []:
        if spec.get("name") in bound:
            raise VisualError("name_taken", f"`{spec.get('name')}` is already used in this workflow")
        stub_lines.extend(_step_stub(spec) + ["", ""])
        bound.add(str(spec.get("name")))

    edits: list[tuple[int, int, list[str]]] = []  # (start index, end index, new lines), 0-based, end exclusive
    if node is not None:
        s = min(d.lineno for d in node.decorator_list) - 1
        edits.append((s, node.end_lineno, stub_lines + flow_lines))
    else:
        last = len(lines)
        while last > 0 and not lines[last - 1].strip():
            last -= 1
        blank = ["", ""] if last else []
        edits.append((last, len(lines), blank + stub_lines + flow_lines))

    # imports for recipes / workflows the flow now calls, and coco's own decorators
    new_imports: list[str] = []
    for callee in sorted(writer.callees):
        if "." not in callee:
            continue
        alias = callee.split(".", 1)[0]
        if alias in bound:
            continue
        if find_recipe(alias) is not None:
            new_imports.append(f"from recipes import {alias}")
        elif loader is not None and loader(alias) is not None:
            new_imports.append(f"import {alias}")
        else:
            continue
        bound.add(alias)
    need_coco = [n for n in ("step" if stub_lines else None, "flow" if node is None else None) if n and n not in bound]
    coco_edit = None
    if need_coco:
        for n in mod_tree.body:
            if isinstance(n, ast.ImportFrom) and n.module == "coco" and n.lineno == n.end_lineno and n.level == 0:
                names = [f"{x.name} as {x.asname}" if x.asname else x.name for x in n.names]
                indent = lines[n.lineno - 1][: len(lines[n.lineno - 1]) - len(lines[n.lineno - 1].lstrip())]
                coco_edit = (n.lineno - 1, n.lineno, [f"{indent}from coco import {', '.join(names + need_coco)}"])
                break
        if coco_edit is None:
            new_imports.insert(0, f"from coco import {', '.join(need_coco)}")
    if coco_edit:
        edits.append(coco_edit)
    if new_imports:
        top_imports = [n for n in mod_tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        if top_imports:
            at = max(n.end_lineno for n in top_imports)
        elif mod_tree.body and isinstance(mod_tree.body[0], ast.Expr) and isinstance(mod_tree.body[0].value, ast.Constant):
            at = mod_tree.body[0].end_lineno
            new_imports = [""] + new_imports
        else:
            at = 0
            new_imports = new_imports + [""]
        edits.append((at, at, new_imports))

    for s, e, new in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        lines[s:e] = new
    out = "\n".join(lines) + "\n"
    try:
        ast.parse(out)
    except SyntaxError as e:  # pragma: no cover - every piece was checked above
        raise VisualError("codegen_failed", f"the generated code does not parse: {e.msg} (line {e.lineno})")
    return out


def diagnostics(source: str, name: str | None = None, loader: Loader | None = None) -> list[Diagnostic]:
    return analyze(source, name, loader).diagnostics
