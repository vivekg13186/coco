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
| [`pdf`](pdf.py) | `merge`, `split`, `extract_pages`, `remove_pages`, `organize`, `rotate`, `compress`, `ocr`, `images_to_pdf`, `pdf_to_images`, `office_to_pdf`, `extract_text`, `add_watermark`, `add_page_numbers`, `protect`, `unlock`, `info` | optional `pdf.base_dir` for relative paths |
| [`files`](files.py) | `read_text`, `read_lines`, `read_json`, `write_text`, `append_text`, `write_lines`, `write_json`, `list_dir`, `make_dir`, `path_info`, `join_path` | optional `files`: `base_dir`, `root` |
| [`scrape`](scrape.py) | `scrape_page`, `fetch_page`, `extract`, `extract_items`, `next_page`, `find_links` (web scraping with CSS selectors, pagination) | optional `scrape`: `user_agent`, `delay`, `timeout`, `headers`, `respect_robots` |
| [`baw`](baw.py) | `start_service`, `get_service_data`, `get_task`, `assign_task`, `get_process`, `send_message`, `list_process_apps`, `list_toolkits`, and on the Workflow (standard) REST API `start_process`, `list_processes`, `get_process_instance`, `delete_process`, `list_user_tasks`, `get_user_task`, `claim_user_task`, `complete_user_task`, `fail_user_task` (IBM Business Automation Workflow / IBM BPM) | `baw`: `base_url`, `username` + `password` (traditional BAW) or `username` + `api_key` (Cloud Pak) or `token` / `authorization`, optional `csrf`, `timeout`, `verify_ssl` |
| [`confluence`](confluence.py) | `update_page(title, space, html, create_if_missing=False, message="", parent_id="", settings="confluence")` → `id`, `version`, `url`, `created` | `confluence`: `base_url`, `email` + `token` (Cloud) or `token` / `username` + `password` (Server, Data Center) |

### pdf

The everyday PDF tools, running on your own machine (nothing is uploaded). Every step takes file paths
and writes a new file next to the input (`report.pdf` → `report_compressed.pdf`) unless you pass
`output` / `output_dir`, and returns its `path`, `pages` and `size`. Page lists are 1-based like a print
dialog: `"1-3,5,9-"`, `"-2"` (first two), `"last"`.

```python
from coco import flow
from recipes import pdf


@flow
def monthly_report(files: list[str]) -> dict:
    merged = pdf.merge(files, output="~/Reports/monthly.pdf")
    numbered = pdf.add_page_numbers(merged["path"], template="Page {page} of {total}")
    stamped = pdf.add_watermark(numbered["path"], "CONFIDENTIAL")
    small = pdf.compress(stamped["path"], image_quality=60)
    return small
```

| Step | Does |
| --- | --- |
| `merge(files)` | Combine PDFs in order |
| `split(file, ranges="")` | One file per page, or per range (`"1-3,4-"`) |
| `extract_pages(file, pages)` / `remove_pages(file, pages)` | Keep / drop pages |
| `organize(file, order)` | New page order, e.g. `"3,1,2,4-"` |
| `rotate(file, degrees=90, pages="")` | Rotate clockwise (multiples of 90) |
| `compress(file, image_quality=70, max_image_size=2000)` | Recompress and shrink images, compress content; returns `before`, `after`, `saved_percent` |
| `ocr(file, language="eng")` | Add a searchable text layer to scans (needs `ocrmypdf` + Tesseract: `pip install ocrmypdf`, `brew install tesseract tesseract-lang`) |
| `images_to_pdf(images, page_size="fit")` | JPG/PNG to PDF; `fit`, `a4`, `letter`, `a3` |
| `pdf_to_images(file, dpi=150, format="png")` | Pages to PNG or JPG files |
| `office_to_pdf(file)` | Word, Excel, PowerPoint, OpenDocument to PDF (needs LibreOffice: `brew install --cask libreoffice`) |
| `extract_text(file)` | All text and the text per page |
| `add_watermark(file, text)` | See-through diagonal text such as DRAFT |
| `add_page_numbers(file, template="{page} / {total}")` | Page numbers; position, start, skip a cover |
| `protect(file, password)` / `unlock(file, password)` | Add / remove AES-256 password protection |
| `info(file)` | Pages, size, encrypted, title, author, has text, page size |

Passwords given as inputs are stored in run history like any input. Put the password in an environment
instead and pass its key with `env:`, e.g. `pdf.protect(file, "env:pdf_password")`.

### files

Read and write text, lines and JSON, and list folders. Relative paths start at `files.base_dir` (default: the
engine's working folder); `files.root` keeps every step inside one folder.

```python
from coco import flow
from recipes import files

@flow
def notes_index(folder: str = "notes") -> dict:
    found = files.list_dir(folder, "*.md")
    lines = []
    for f in found["files"]:
        text = files.read_text(f["path"])
        lines = lines + [f["name"] + ": " + str(len(text["text"])) + " characters"]
    files.write_text(folder + "/INDEX.txt", "\n".join(lines))
    return {"count": found["count"]}
```

| Step | Does | Returns |
| --- | --- | --- |
| `read_text(path, encoding="utf-8")` | The whole file | `text`, `path`, `size` |
| `read_lines(path, skip_empty=False)` | The file as lines | `lines`, `count` |
| `read_json(path)` | A JSON file, parsed | the dict, list or value |
| `write_text(path, text, overwrite=True, make_dirs=True)` | Write (replace) a file; folders are created | `path`, `size` |
| `append_text(path, text, newline=True)` | Add to the end (created if missing) | `path`, `size` |
| `write_lines(path, lines, overwrite=True)` | A list as lines | `path`, `count` |
| `write_json(path, data, indent=2, overwrite=True)` | Data as JSON | `path`, `size` |
| `list_dir(path=".", pattern="*", recursive=False, kind="files", include_hidden=False, sort="name")` | Folder entries matching wildcards (`"*.md,*.txt"`); `kind` `files` / `dirs` / `all`; `sort` `name` / `modified` / `size` | `files` (each `name`, `path`, `relative`, `is_dir`, `size`, `modified`, `extension`), `count`, `folder` |
| `make_dir(path)` | Create a folder and its parents | `path`, `created` |
| `path_info(path)` | Whether a path exists and what it is | `exists`, `is_file`, `is_dir`, `size`, `modified`, `extension`, `parent`, ... |
| `join_path(folder, name)` | A folder and a name joined | the path |

### scrape

Fetch pages, read data with CSS selectors, and follow "next" links. Selectors are CSS as in the browser's dev
tools, plus `@attr` for an attribute (`a.title@href`, `img@src`; links come back absolute), `@html` for inner
HTML, and a trailing `[]` for every match as a list (`.tag[]`).

Walking through pages (flows have no `while`: loop over a page limit and stop when there is no next page):

```python
from coco import flow
from recipes import scrape

@flow
def books(start: str = "https://books.toscrape.com/", max_pages: int = 5) -> dict:
    url = start
    rows = []
    for page in range(max_pages):
        if not url:
            break
        p = scrape.scrape_page(url, "article.product_pod",
                               {"title": "h3 a@title", "price": ".price_color", "link": "h3 a@href"})
        rows = rows + p["items"]
        url = p["next_url"]
    return {"books": rows, "count": len(rows)}
```

To open every detail page, collect links with `find_links` (or a `link` field) and loop over them with
`scrape_page(link, "", {"description": "#product_description + p"})`.

| Step | Does | Returns |
| --- | --- | --- |
| `scrape_page(url, item="", fields=None, next_selector="")` | Fetch and read a page: one dict per `item` match, or `fields` once for the page; plus the next page's URL | `url`, `title`, `items`, `data`, `next_url` |
| `fetch_page(url)` | Download a page (follows redirects) | `url`, `status`, `title`, `html` |
| `extract(html, fields, base_url="")` | Fields from page HTML | a dict by field name (None when missing) |
| `extract_items(html, item, fields, base_url="")` | One dict of fields per repeated element | `items`, `count` |
| `next_page(html, base_url, selector="")` | The next page's URL: `selector`, else `rel="next"`, else a link reading Next / › / » | `next_url` ("" on the last page), `has_next` |
| `find_links(html, base_url, selector="a", pattern="", same_site=False)` | Absolute, de-duplicated links, filtered by regex and site | `links`, `count` |

Requests wait `delay` seconds (default 1) between hits to the same host and check robots.txt first
(`respect_robots`, default true). Every request shows in the run's Network tab. Pages that build their content with
JavaScript need a browser and are not covered. Only scrape sites whose terms allow it.

### baw

IBM Business Automation Workflow and IBM BPM, through two of their REST APIs: the BPD REST API
(`/rest/bpm/wle/v1`) and the Workflow (standard) REST API (`/bpm`, IBM BPM 8.5.7 and later). On premises or in
Cloud Pak for Business Automation. A CSRF token is fetched from `/bpm/system/login` and renewed once if it expires.

```python
from coco import flow
from recipes import baw

@flow
def request_position(name: str, approver: str) -> dict:
    run = baw.start_service("HR@Create Requisition", {"name": name})
    values = baw.get_service_data(run["key"], "requisition")
    return {"status": run["status"], "requisition": values["requisition"]}
```

```json
{ "baw": { "base_url": "https://baw.example.com:9443", "username": "deadmin", "password": "..." } }
```

On Cloud Pak for Business Automation, basic auth and IAM tokens are refused (401). Use a Platform UI (Zen) API
key, which the recipe sends as `Authorization: ZenApiKey base64(username:api_key)`:

```json
{ "baw": { "base_url": "https://cpd-<namespace>.apps.<cluster>/bas", "username": "you", "api_key": "..." } }
```

or a Zen access token as `token` (sent as `Bearer`), or any full header value as `authorization`.

Requests send `Origin` / `Referer` headers for the `base_url` host and put parameters in the query string, which
BAW's CSRF filter expects ("This request was blocked during CSRF Filtering!" otherwise). Use the host the server
is really reached on as `base_url`; `referer: false` and `form_body: true` turn these off.

Every HTTP request and response shows in the run's **Network** tab (Coco records all calls steps make with
`requests`), with Authorization headers reduced to their scheme (`ZenApiKey ***`) and tokens and cookies hidden.

| Step | Does | Returns |
| --- | --- | --- |
| `start_service(service, params=None, snapshot_id="", create_task=False)` | Start a service (`ACRONYM@Service name` or model ID) with input variables; runs until its end, a coach or an error (`POST /service/{id}?action=start`) | `status`, `key`, `step`, `data` |
| `get_service_data(instance_id, fields="")` | Variables of a running service (`key` such as `@2`) or a task (`GET /service/{id}?action=getData`); `fields` is a comma-separated list | the variables, by name |
| `get_task(task_id)` | A task's details (`GET /task/{id}`) | `task_id`, `name`, `state`, `status`, `assigned_to`, `assigned_to_type`, `owner`, `process_id`, `task` |
| `assign_task(task_id, to_user="", to_group="", to_team="", to_me=False, back=False)` | Assign a task; set exactly one target (`PUT /task/{id}?action=assign`) | `task_id`, `state`, `assigned_to`, `assigned_to_type`, `task` |
| `get_process(instance_id, task_limit=0)` | A process instance (`GET /process/{id}`) | `process_id`, `name`, `state`, `execution_state`, `app_acronym`, `snapshot`, `variables`, `tasks`, `process` |
| `send_message(process_app, event="", uca="", snapshot="", params=None, message="")` | Send an event message to an undercover agent (`POST /process?action=sendMessage`); the `<eventmsg>` XML is built from `params` (a dict value becomes a business object), or pass your own as `message` | `sent`, `message` (the XML sent) |
| `list_process_apps()` / `list_toolkits()` | Installed process apps / toolkits the user may read (`GET /processApps`, `GET /toolkit`) | `apps` / `toolkits`: `acronym`, `name`, `id`, `default_version`, `snapshots` |

**Workflow (standard) REST API** — processes by model and container (process app acronym), data as plain
dicts (the recipe turns them into the API's `[{"name", "data"}]` lists, and merges the `input`, `internal` and
`output` lists it gets back into one `variables` dict). Shapes follow the API's Swagger (`GET /bpm/docs`):

| Step | Does | Returns |
| --- | --- | --- |
| `start_process(model, container, inputs=None, version="", branch="", with_data=True)` | Start a process (`POST /bpm/processes`) | `process_id`, `name`, `state`, `version`, `variables`, `process` |
| `list_processes(model="", containers="", states="", search="", sort="", size=0, offset=0)` | Process instances (`GET /bpm/processes`, administrators only); states `running`, `finished`, `terminated`, `suspended`, `stopped`, `did_not_start`; unknown filters give an empty list | `processes`, `count`, `next` |
| `get_process_instance(process_id, with_data=True, with_actions=False)` | A process instance (`GET /bpm/processes/{id}`) | `process_id`, `name`, `state`, `model`, `container`, `version`, `creation_time`, `due_date`, `variables`, `actions`, `process` |
| `delete_process(process_id)` | Delete a process instance (`DELETE /bpm/processes/{id}`); cannot be undone | `deleted`, `process_id` |
| `list_user_tasks(states="ready", model="", process_id="", sort="", size=0, offset=0)` | User tasks (`GET /bpm/user-tasks`); states `ready`, `claimed`, `completed`, `terminated`, `suspended` | `tasks`, `count`, `next` |
| `get_user_task(task_id, with_data=True, with_actions=True)` | A user task with its data and allowed actions (`GET /bpm/user-tasks/{id}`) | `task_id`, `name`, `state`, `owner`, `process_id`, `process_name`, `due_date`, `variables`, `actions`, `task` |
| `claim_user_task(task_id)` | Claim it for the calling user (`POST .../claim`) | `task_id`, `state`, `owner`, `variables`, `task` |
| `complete_user_task(task_id, outputs=None)` | Complete it with output variables (`POST .../complete`) | `task_id`, `state`, `variables`, `task` |
| `fail_user_task(task_id, code, data=None)` | End it with an error code matching an end error event (`POST .../fail`) | `task_id`, `state`, `task` |

Every step takes `settings="baw"` to use another environment key.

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

## Icon and colour

A recipe can set `ICON = "pi pi-file-pdf"` (a [PrimeIcons](https://primevue.org/icons) class) and
`COLOR = "#e5322d"` at the top level. The visual builder and the Recipes view show them; without them a recipe
gets a box icon in a colour picked from its name.
