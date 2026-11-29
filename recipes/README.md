# Recipes

Recipes are ready-made steps that any workflow can use. Each recipe is one workflow file in this folder;
import it with `from recipes import <name>` and call its steps from a flow:

```python
from coco import flow
from recipes import confluence


@flow
def publish(html: str) -> dict:
    page = confluence.update_page("Release notes", "ENG", html, message="Published by coco")
    return page
```

In the UI, the **Recipes** view lists every recipe with its steps, their inputs and documentation, a
**Copy call** button and **Try it**, which opens a new workflow that calls the step.

## Available recipes

| Recipe | Steps | Settings (in the run environment) |
| --- | --- | --- |
| [`confluence`](confluence.py) | `update_page(title, space, html, create_if_missing=False, message="", parent_id="", settings="confluence")` → `id`, `version`, `url`, `created` | `confluence`: `base_url`, `email` + `token` (Cloud) or `token` / `username` + `password` (Server, Data Center) |

### confluence.update_page

Finds the page by its title in the space with key `space` and replaces its content with `html`, in
Confluence [storage format](https://confluence.atlassian.com/doc/confluence-storage-format-790796544.html)
(XHTML such as `<h1>Title</h1><p>Text</p>`). The version goes up by one, with `message` as the version
comment. If someone saved the page in the meantime, it tries once more. A missing page fails the step,
unless `create_if_missing=True`, which creates it (under `parent_id` if given).

Put the connection in an environment, for example `dev`:

```json
{
  "confluence": {
    "base_url": "https://your-site.atlassian.net",
    "email": "you@example.com",
    "token": "<API token from https://id.atlassian.com/manage-profile/security/api-tokens>"
  }
}
```

Confluence Cloud uses REST API v2; Server and Data Center use REST API v1. The kind is taken from the URL
(`*.atlassian.net` is Cloud); set `"api": "cloud"` or `"server"` to choose. For Server / Data Center, use
the URL with its context path and a personal access token as `token`. Optional: `"timeout"` (seconds,
default 30) and `"verify_ssl": false`. To use a second Confluence, add its settings under another key and
pass `settings="that_key"`.

## Writing a recipe

A recipe is a normal workflow file: `@step` functions (and optionally `@flow`s and classes), with a module
docstring that says what it does and which settings it needs. Recipe steps should:

- take their connection settings from `env` (under one key, overridable with a `settings` argument), never
  from inputs, so secrets stay out of run history;
- return named outputs (`-> {"id": str, ...}`) and raise an exception with a clear message on failure;
- log what they do with `log(...)`, without logging secrets.

Recipes are looked up in, first match wins:

1. the folders in `COCO_RECIPES` (separated by `:`, or `;` on Windows),
2. `~/.coco/recipes` (your own recipes),
3. this folder (the built-in recipes).

Files starting with `_` or `test` are ignored. Tests live in `recipes/tests` and run with
`pytest recipes`; `tests/test_confluence.py` shows how to test a recipe against a small fake server.
