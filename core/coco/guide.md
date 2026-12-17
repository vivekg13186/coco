# Writing Coco workflows

Coco runs workflows written as plain Python files. Use these rules whenever you write or change a Coco
workflow. Generate code that passes `coco check`; never invent recipe steps or APIs that are not listed here.

## Shape of a workflow file

```python
from coco import step, flow, log, env
from recipes import scrape            # optional: built-in recipes (catalog below)


class Order:                          # a data shape; becomes a validated model
    id: str
    total: float = 0


@step
def load_orders(path: str) -> list[Order]:
    """One line saying what the step does (shown in the UI)."""
    ...                               # any Python: libraries, try/except, loops, comprehensions


@flow
def main(path: str, limit: int = 10) -> {"count": int, "orders": list}:
    """What the flow does."""
    orders = load_orders(path)
    if len(orders) > limit:
        warn("more orders than the limit", len(orders))
    return {"count": len(orders), "orders": orders}
```

- **Top level** may only hold imports, classes, functions and literal constants (`BASE = "https://x"`).
  No code that runs on load, no function calls in constants (E110).
- **`@step`** functions do the real work and are ordinary Python. Imports at the top of the file are
  available in steps. Steps must not be `async`.
- **`@flow`** functions only wire steps together, in a restricted subset of Python (next section).
- **Helpers**: plain functions without a decorator may be used by steps, never by flows.
- **Classes** are data shapes: fields with type hints and literal defaults, no methods needed.
- The workflow's **name** is set in the Coco UI (or is the file name on the command line), not in code.
  Another workflow imports it by that name: `import shared` then `shared.step_name(...)`.

## Inputs and outputs

- Inputs are the function parameters with Python hints: `str`, `int`, `float`, `bool`, `dict`, `list`,
  `list[T]`, `T | None`, `Any`, or a class. Defaults make an input optional; defaults must be literals.
- Outputs come from the `->` hint:

  | Hint | Outputs | Caller gets |
  | --- | --- | --- |
  | `-> str` | one output `result` | `x = step()` gives the value |
  | `-> {"a": int, "b": str}` | named outputs (return a dict with those keys) | `r = step()` gives a dict: `r["a"]`; or `a, b = step()` |
  | `-> tuple[int, str]` | `result1`, `result2` | `x, y = step()` |
  | `-> None` | nothing | call it as a statement: `step()` |
  | no hint | whatever is returned | the value |

- Prefer named outputs for steps that return several things; keep names short and snake_case.

## What a flow may contain

Allowed:
- assignments: `n = 0`, `total: float = 0`, `n += 1`, `a, b = step(x)`
- step and sub-flow calls **as whole statements only**: `x = step(a, b=2)`, `step(x)`. Never nest a call
  inside an expression (`log(step(x))`, `step(x)["k"]` and `return step(x)` are errors E226/E227): assign
  first, then use the variable.
- expressions: arithmetic, comparisons, `and/or/not`, `in`, `is None`, `x if c else y`, indexing and slicing
  (`d["k"]`, `items[0]`, `items[1:3]`), f-strings, list/dict/set/tuple literals, method calls on values
  (`s.upper()`, `d.get("k", 0)`, `", ".join(names)`, `items.append(x)`)
- builtins: `len min max abs round sum str int float bool sorted list dict enumerate zip any all range`
- `if` / `elif` / `else`
- `for x in items:`, `for i in range(n):`, `for i, x in enumerate(items):`, `break`, `continue`
- parallel loops: `for x in parallel(items, workers=4):` (see below)
- `log(...)`, `info`, `warn`, `error`, `debug`, `log_table(rows)`, `print(...)`
- reading `env` (the run environment: `env.api.url`, `env["key"]`, `env.get("key", default)`) and module
  constants
- `return {...}` / `return value`

Not allowed in flows (move it into a `@step`): `while`, `try`/`except`, `with`, `raise`, `import`, `def`,
`lambda`, list/dict comprehensions, generator expressions, `:=`, calling plain functions or library code,
creating class instances, `isinstance`, `open`. A flow cannot call itself (no recursion).

Reserved names that a flow cannot assign: `log info warn warning error debug log_table print env context
step flow Model`. Pick other variable names (e.g. `meta`, not `info`).

Use `True`, `False`, `None` (never `true`, `false`, `null`).

### Building lists in a flow

No comprehensions in flows; build lists with a loop, or do it in a step:

```python
rows = []
for item in items:
    r = enrich(item)
    rows = rows + [r]          # or rows.append(r)
```

### Walking pages or retrying (no `while`)

Loop over a limit and stop with `break`:

```python
url = start
for page in range(max_pages):
    if not url:
        break
    p = scrape.scrape_page(url, "article", {"title": "h2"})
    rows = rows + p["items"]
    url = p["next_url"]
```

### Parallel loops

`for x in parallel(items, workers=4):` runs items at the same time (workers 1–64, default 4). Rules:
- Inside, you may read variables from before the loop but not change them (E240). Use new names.
- A name set inside is a list after the loop, one value per item, in input order:
  `for f in parallel(files): r = pdf.info(f)` then `r` is a list.
- No `break` or `return` inside (E241); `continue` ends one item.
- Use it for waiting work (HTTP, APIs, files), not CPU-heavy work.

## Steps: good practice

- One clear job per step, a one-line docstring, typed inputs and outputs.
- Steps may use any library installed in Coco's virtualenv (`requests`, `beautifulsoup4`, `pypdf`, ...);
  mention any other package the code needs so the user can `pip install` it.
- Read settings and secrets from `env`, never hard-code credentials: `env.get("myapi")["token"]`.
- Raise an exception with a clear message to fail a step; `log(...)` progress and key values.
- HTTP calls made with `requests` are recorded automatically (Network tab, secrets masked); set a `timeout`.

## Recipes

Recipes are reusable steps: `from recipes import pdf` then `pdf.merge(files, output)`. Only use the
recipes and steps listed in the catalog below, with their exact input names. Recipe settings (URLs, tokens)
come from the run environment under the key named in the recipe's description, e.g.
`{"baw": {"base_url": "...", "username": "...", "api_key": "..."}}`.

## Checking and delivering

1. Write the workflow to a `.py` file.
2. Run `coco check path/to/workflow.py` and fix every error (warnings about types are allowed). Run it
   from the Coco virtualenv so recipes and imports resolve.
3. Optionally run a flow: `coco run path/to/workflow.py main -s path=data.csv --env env.json`.
4. Add it to the Coco engine: import the file in the UI (Workflows > Import file), or
   `POST /api/v1/workflows` with `{"name": "<workflow name>", "source": "<file text>"}`.

When asked for a workflow, give the complete file, then one line per flow on how to run it and which
`env` settings it needs.
