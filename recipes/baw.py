"""IBM Business Automation Workflow (BAW) and IBM BPM: processes, services, tasks and event messages.

Two of its REST APIs, on premises or in Cloud Pak for Business Automation:

- the BPD REST API (`/rest/bpm/wle/v1`): start_service, get_service_data, get_task, assign_task, get_process,
  send_message, list_process_apps, list_toolkits;
- the Workflow (standard) REST API (`/bpm`, IBM BPM 8.5.7 and later): start_process, list_processes,
  get_process_instance, delete_process, list_user_tasks, get_user_task, claim_user_task, complete_user_task,
  fail_user_task. These name processes by model and container (process app acronym) and pass data as
  plain JSON.

Settings come from the run environment, under `baw`:

    {
      "baw": {
        "base_url": "https://baw.example.com:9443",
        "username": "deadmin",
        "password": "<password>"
      }
    }

- `base_url` is the server without `/rest/...`; on Cloud Pak include the context path, for example
  `https://cpd-host/bas`.
- Credentials, first match wins:
  - `authorization`: the whole Authorization header value, sent as it is;
  - `username` + `api_key`: a Cloud Pak Platform UI (Zen) API key, sent as `Authorization: ZenApiKey <base64 of
    username:api_key>` (generate one under Profile and settings > API key);
  - `token`: a Zen access token, sent as `Authorization: Bearer ...` (an IAM token or an API key here gives 401);
  - `username` + `password`: basic auth (traditional BAW; on Cloud Pak use an API key instead).
- A CSRF token is fetched from `/bpm/system/login` before the first call and sent as `BPMCSRFToken`; an
  expired token is renewed once. Set `"csrf": false` for servers without CSRF protection.
- Requests carry `Origin` and `Referer` headers for `base_url`'s host, which BAW's CSRF filter checks;
  `"referer": false` leaves them out. Parameters go in the query string; `"form_body": true` sends POST
  parameters as a form body instead (long values always go in the body).
- Every request and response shows in the run's Network tab (Coco's HTTP inspector), secrets masked.
- Optional: `"timeout"` in seconds (default 30), `"verify_ssl": false` for self-signed certificates.

Use another environment key with `settings="baw_test"` to talk to more than one server.

Services are named `<process app or toolkit acronym>@<service name>` (for example `HR@Create Requisition`)
or by their model ID (`1.0ff035eb-...`). Task IDs are the numeric `tkiid` of a task.
"""
import base64
import json
import re
from typing import Any
from urllib.parse import urlencode, urlsplit
from xml.sax.saxutils import escape, quoteattr

import requests

from coco import step, log, env

ICON = "pi pi-sitemap"
COLOR = "#0f62fe"

API = "/rest/bpm/wle/v1"          # BPD REST API
STD_API = "/bpm"                   # Workflow (standard) REST API: /bpm/processes, /bpm/user-tasks


class BawError(Exception):
    """A BAW request failed; the message includes BAW's own error number and text."""


# ---------------------------------------------------------------- connection
def _settings(key: str) -> dict:
    cfg = env.get(key)
    if not cfg:
        if not len(env):
            raise BawError(f"this run has no environment, so there are no `{key}` settings: choose the "
                           f"environment that holds them when you start the run (or make it the default)")
        raise BawError(f"the run environment has no `{key}` settings (its keys: {', '.join(sorted(env)) or 'none'}): "
                       f"add base_url and credentials (username and password, or token) under `{key}`")
    cfg = dict(cfg.to_dict() if hasattr(cfg, "to_dict") else cfg)
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    if not base:
        raise BawError(f"`{key}.base_url` is missing")
    for suffix in (API, "/rest/bpm/wle", "/rest"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    cfg["base_url"] = base
    return cfg


def _client(key: str) -> dict:
    """A connection: settings, an authenticated session, and whether the CSRF login was done.
    (A dict, not a class: classes in a workflow file are data models.)"""
    cfg = _settings(key)
    s = requests.Session()
    s.headers["Accept"] = "application/json"
    s.verify = cfg.get("verify_ssl", True)
    if cfg.get("authorization"):
        s.headers["Authorization"] = str(cfg["authorization"]).strip()
        auth = "the `authorization` header"
    elif cfg.get("api_key"):
        if not cfg.get("username"):
            raise BawError("`api_key` needs `username` too (the user the API key belongs to)")
        pair = f"{str(cfg['username']).strip()}:{str(cfg['api_key']).strip()}".encode()
        s.headers["Authorization"] = "ZenApiKey " + base64.b64encode(pair).decode()
        auth = f"the API key of `{cfg['username']}` (ZenApiKey)"
    elif cfg.get("token"):
        token = str(cfg["token"]).strip()
        if token.lower().startswith(("bearer ", "zenapikey ", "basic ")):
            raise BawError("`token` should be the token alone; put a full header value in `authorization`")
        s.headers["Authorization"] = f"Bearer {token}"
        auth = "the bearer `token`"
    elif cfg.get("username") and cfg.get("password"):
        s.auth = (str(cfg["username"]), str(cfg["password"]))
        auth = f"basic auth as `{cfg['username']}`"
    else:
        raise BawError("no credentials: set `username` and `password`, or `username` and `api_key`, or `token`, "
                       "or `authorization`")
    # Same-origin Origin/Referer: BAW's CSRF filter on /rest/bpm/wle checks them on POST and PUT.
    origin = urlsplit(cfg["base_url"])
    if cfg.get("referer", True) and origin.scheme and origin.netloc:
        s.headers["Origin"] = f"{origin.scheme}://{origin.netloc}"
        s.headers["Referer"] = cfg["base_url"] + "/"
    return {"cfg": cfg, "base": cfg["base_url"], "session": s, "auth": auth,
            "csrf_done": not cfg.get("csrf", True)}


def _send(c: dict, method: str, url: str, **kw: Any) -> requests.Response:
    """Send one request. Coco records every request a step makes (headers, bodies, status, timing, secrets
    masked) as an `http` event: see the run's Network tab."""
    try:
        return c["session"].request(method, url, timeout=c["cfg"].get("timeout", 30), **kw)
    except requests.RequestException as e:
        raise BawError(f"{method} {url} failed: {e}") from None


def _login(c: dict) -> None:
    """Get a CSRF token (BAW 18.0.0.1 and later); older servers have no login API and need none."""
    url = f"{c['base']}/bpm/system/login"
    # the Swagger spelling (refresh_groups) and the one in older docs (refresh-groups)
    r = _send(c, "POST", url, json={"refresh_groups": False, "requested_lifetime": 7200,
                                    "refresh-groups": False, "requested-lifetime": 7200},
              headers={"Content-Type": "application/json"})
    if r.status_code == 404:
        c["csrf_done"] = True
        return
    if r.status_code >= 400:
        raise BawError(f"POST {url} -> {r.status_code}{_hint(r.status_code, c)}: {_detail(r)}")
    try:
        token = r.json().get("csrf_token")
    except ValueError:
        raise BawError(f"POST {url} did not return JSON: the server answered with a page instead (often a "
                       f"login page: the credentials, {c['auth']}, were not accepted, or base_url is not the "
                       f"API's root, e.g. https://<host>/bas on Cloud Pak): {r.text[:200]}") from None
    if token:
        c["session"].headers["BPMCSRFToken"] = token
    c["csrf_done"] = True


def _call(c: dict, method: str, path: str, *, params: dict | None = None, form: dict | None = None,
          json_body: Any = None, standard: bool = False) -> Any:
    """One request. `standard` calls the Workflow (standard) REST API under `/bpm`, whose responses are the
    objects themselves; otherwise the BPD REST API under `/rest/bpm/wle/v1`, whose responses wrap them in
    `{"status", "data"}`."""
    if not c["csrf_done"]:
        _login(c)
    url = f"{c['base']}{STD_API if standard else API}{path}"
    if form is not None and not c["cfg"].get("form_body") and len(urlencode(form)) < 6000:
        # parameters in the query string, as IBM's samples do; a form body only for long values, since BAW's
        # CSRF filter blocks form posts it cannot trace to its own pages
        params, form = {**(params or {}), **form}, None
    for attempt in (1, 2):
        r = _send(c, method, url, params=params, data=form, json=json_body)
        if r.status_code == 403 and "CWTBG0651E" in r.text and attempt == 1 and c["cfg"].get("csrf", True):
            log("the CSRF token was not accepted; getting a new one")
            _login(c)
            continue
        break
    if r.status_code == 403 and "CSRF Filtering" in r.text:
        raise BawError(f"{method} {path} -> 403: BAW's CSRF filter blocked the request (it sent BPMCSRFToken "
                       f"{'yes' if 'BPMCSRFToken' in c['session'].headers else 'no'}, Origin "
                       f"{c['session'].headers.get('Origin', 'none')}). Check that `base_url` is the host the "
                       f"server is reached on (the Origin must match it or be in the server's allowed referers), "
                       f"and that `csrf` is not false: {_detail(r)}")
    if r.status_code >= 400:
        raise BawError(f"{method} {path} -> {r.status_code}{_hint(r.status_code, c)}: {_detail(r)}")
    if not r.content:
        return {}
    try:
        body = r.json()
    except ValueError:
        raise BawError(f"{method} {path} did not return JSON: {r.text[:200]}") from None
    if isinstance(body, dict) and str(body.get("status", "200")).lower() == "error":
        raise BawError(f"{method} {path}: {_detail(r)}")
    if standard or not isinstance(body, dict):
        return body
    return body.get("data", body)


def _hint(code: int, c: dict | None = None) -> str:
    if code == 401:
        used = c["auth"] if c else "the credentials"
        return (f" (the server did not accept {used}. On Cloud Pak use `username` + `api_key`, or a Zen access "
                f"token as `token`, not an IAM token; basic auth works on traditional BAW)")
    return {403: " (the user may not have permission)", 404: " (not found: check the name or ID)"}.get(code, "")


def _detail(r: requests.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return r.text[:500]
    if not isinstance(body, dict):
        return str(body)[:500]
    data = body.get("Data") or body.get("data") or body
    if isinstance(data, dict):
        num = data.get("errorNumber") or data.get("error_number") or ""
        msg = data.get("errorMessage") or data.get("error_message") or data.get("message") or ""
        if msg:
            return f"{num} {msg}".strip()
    return json.dumps(body)[:500]


def _id(value: Any, what: str) -> str:
    text = str(value if value is not None else "").strip()
    if not text:
        raise BawError(f"{what} is empty")
    return text


# ---------------------------------------------------------------- steps
@step
def start_service(service: str, params: dict | None = None, snapshot_id: str = "", create_task: bool = False,
                  settings: str = "baw") -> {"status": str, "key": str, "step": str, "data": dict}:
    """Start a service and run it until it stops: at its end, at a coach, or at an error.

    `service` is `<acronym>@<service name>` or the service's model ID; `params` are its input variables
    (any JSON-like values). Without `snapshot_id` the tip of the default track is used. `create_task` makes
    BAW create a task for the run (needed for service flows started asynchronously).

    Returns `status` (`end`, `coach`, `running`, `error`), `key` (the service instance ID, for get_service_data
    and to resume it), `step` (the current step) and `data` (the service's variables).
    """
    name = _id(service, "service")
    form: dict[str, str] = {"action": "start", "parts": "all"}
    if params:
        form["params"] = json.dumps(params, default=str)
    if snapshot_id:
        form["snapshotId"] = snapshot_id
    if create_task:
        form["createTask"] = "true"
    data = _call(_client(settings), "POST", f"/service/{requests.utils.quote(name, safe='@')}", form=form)
    out = {"status": str(data.get("serviceStatus") or ""), "key": str(data.get("key") or ""),
           "step": str(data.get("step") or ""), "data": data.get("data") or {}}
    log(f"started {name}: {out['status']}" + (f" at `{out['step']}`" if out["step"] else "") + f" (key {out['key']})")
    if out["status"] == "error":
        raise BawError(f"service {name} stopped with an error at `{out['step']}`")
    return out


@step
def get_service_data(instance_id: str, fields: str = "", settings: str = "baw") -> dict:
    """Variables of a running service: `instance_id` is the `key` from start_service (`@123`) or a task ID.

    `fields` is a comma-separated list of variable names (empty: all input, output and private variables).
    Returns the variables as a dict, by name.
    """
    iid = _id(instance_id, "instance_id")
    query: dict[str, str] = {"action": "getData", "parts": "all"}
    names = [f.strip() for f in str(fields or "").split(",") if f.strip()]
    if len(names) == 1:
        query["field"] = names[0]
    elif names:
        query["fields"] = ",".join(names)
    data = _call(_client(settings), "GET", f"/service/{requests.utils.quote(iid, safe='@')}", params=query)
    if isinstance(data.get("resultMap"), dict):
        values = data["resultMap"]
    else:
        raw = data.get("result")
        try:
            values = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except ValueError:
            values = {"result": raw}
    if len(names) == 1 and not (isinstance(values, dict) and names[0] in values):
        values = {names[0]: values}
    log(f"read {len(values) if isinstance(values, dict) else 1} variable(s) of {iid}")
    return values if isinstance(values, dict) else {"result": values}


def _task_out(t: dict) -> dict:
    return {"task_id": str(t.get("tkiid") or ""), "name": str(t.get("name") or t.get("displayName") or ""),
            "state": str(t.get("state") or ""), "status": str(t.get("status") or ""),
            "assigned_to": str(t.get("assignedTo") or ""), "assigned_to_type": str(t.get("assignedToType") or ""),
            "owner": str(t.get("owner") or ""), "process_id": str(t.get("piid") or ""), "task": t}


@step
def get_task(task_id: str, settings: str = "baw") -> {"task_id": str, "name": str, "state": str, "status": str,
                                                       "assigned_to": str, "assigned_to_type": str, "owner": str,
                                                       "process_id": str, "task": dict}:
    """A task's details: its name, state (`STATE_READY`, `STATE_CLAIMED`, `STATE_FINISHED`, ...), status,
    who it is assigned to, its process instance ID, and the full task record (with `data` and `actions`)."""
    tid = _id(task_id, "task_id")
    t = _call(_client(settings), "GET", f"/task/{requests.utils.quote(tid)}", params={"parts": "all"})
    out = _task_out(t)
    log(f"task {tid} `{out['name']}`: {out['state']}, assigned to {out['assigned_to'] or 'nobody'}")
    return out


@step
def assign_task(task_id: str, to_user: str = "", to_group: str = "", to_team: str = "", to_me: bool = False,
                back: bool = False, settings: str = "baw") -> {"task_id": str, "state": str, "assigned_to": str,
                                                                "assigned_to_type": str, "task": dict}:
    """Assign a task: to a user, a group or a team (by name), to the calling user (`to_me`), or back to its
    original owner (`back`). Set exactly one of them."""
    tid = _id(task_id, "task_id")
    choice = {k: v for k, v in (("toUser", str(to_user or "").strip()), ("toGroup", str(to_group or "").strip()),
                                ("toTeam", str(to_team or "").strip()), ("toMe", "true" if to_me else ""),
                                ("back", "true" if back else "")) if v}
    if len(choice) != 1:
        raise BawError("set exactly one of to_user, to_group, to_team, to_me or back "
                       f"(got {', '.join(choice) or 'none'})")
    t = _call(_client(settings), "PUT", f"/task/{requests.utils.quote(tid)}",
                               params={"action": "assign", "parts": "all", **choice})
    out = _task_out(t)
    who = next(iter(choice.items()))
    log(f"assigned task {tid} ({who[0]}{'' if who[1] == 'true' else ' ' + who[1]}): now {out['assigned_to'] or '?'}")
    return {k: out[k] for k in ("task_id", "state", "assigned_to", "assigned_to_type", "task")}


# ---------------------------------------------------------------- process apps, toolkits, processes, messages
def _apps(items: list) -> list:
    out = []
    for a in items or []:
        out.append({"acronym": str(a.get("shortName") or ""), "name": str(a.get("name") or ""),
                    "id": str(a.get("ID") or ""), "description": str(a.get("description") or ""),
                    "default_version": str(a.get("defaultVersion") or ""),
                    "snapshots": [{"name": str(sn.get("name") or ""), "acronym": str(sn.get("acronym") or ""),
                                   "id": str(sn.get("ID") or ""), "active": bool(sn.get("active")),
                                   "active_since": sn.get("activeSince")}
                                  for sn in a.get("installedSnapshots") or []]})
    return out


def _listed(data: Any, *keys: str) -> list:
    if isinstance(data, list):
        return data
    for k in keys:
        if isinstance(data.get(k), list):
            return data[k]
    return []


@step
def list_process_apps(settings: str = "baw") -> {"apps": list}:
    """The process applications the user may read, each with `acronym`, `name`, `id`, `default_version` and
    its installed `snapshots` (`name`, `acronym`, `id`, `active`)."""
    data = _call(_client(settings), "GET", "/processApps")
    apps = _apps(_listed(data, "processAppsList"))
    log(f"{len(apps)} process app(s): " + ", ".join(a["acronym"] for a in apps[:20]))
    return {"apps": apps}


@step
def list_toolkits(settings: str = "baw") -> {"toolkits": list}:
    """The toolkits the user may read, in the same shape as list_process_apps."""
    data = _call(_client(settings), "GET", "/toolkit")
    kits = _apps(_listed(data, "toolkitsList", "processAppsList", "toolkits"))
    log(f"{len(kits)} toolkit(s): " + ", ".join(k["acronym"] for k in kits[:20]))
    return {"toolkits": kits}


@step
def get_process(instance_id: str, task_limit: int = 0, settings: str = "baw") -> {
        "process_id": str, "name": str, "state": str, "execution_state": str, "app_acronym": str,
        "snapshot": str, "variables": dict, "tasks": list, "process": dict}:
    """A process instance: its `state` (`STATE_RUNNING`, `STATE_COMPLETED`, ...), `execution_state`, process
    app and snapshot, its `variables`, its `tasks` (`task_id`, `name`, `state`, `status`, `assigned_to`) and the
    full record. `task_limit` caps how many tasks are returned (0: all)."""
    pid = _id(instance_id, "instance_id")
    query: dict[str, Any] = {"parts": "all"}
    if task_limit and task_limit > 0:
        query["taskLimit"] = int(task_limit)
    p = _call(_client(settings), "GET", f"/process/{requests.utils.quote(pid)}", params=query)
    variables = p.get("variables")
    if not isinstance(variables, dict):
        variables = (p.get("data") or {}).get("variables") if isinstance(p.get("data"), dict) else None
    tasks = [{"task_id": str(t.get("tkiid") or ""), "name": str(t.get("name") or t.get("displayName") or ""),
              "state": str(t.get("state") or ""), "status": str(t.get("status") or ""),
              "assigned_to": str(t.get("assignedTo") or t.get("teamDisplayName") or "")}
             for t in p.get("tasks") or []]
    out = {"process_id": str(p.get("piid") or pid), "name": str(p.get("name") or ""),
           "state": str(p.get("state") or ""), "execution_state": str(p.get("executionState") or ""),
           "app_acronym": str(p.get("processAppAcronym") or ""), "snapshot": str(p.get("snapshotName") or ""),
           "variables": variables if isinstance(variables, dict) else {}, "tasks": tasks, "process": p}
    log(f"process {out['process_id']} `{out['name']}`: {out['state']}, {len(tasks)} task(s)")
    return out


def _cdata(text: str) -> str:
    return "<![CDATA[" + text.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def _xml_value(tag: str, value: Any) -> str:
    """One `<tag type="...">value</tag>`; a dict becomes nested elements (a business object)."""
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_.-]*$", tag):
        raise BawError(f"`{tag}` cannot be used as a parameter or field name in an event message")
    if isinstance(value, dict):
        return f"<{tag}>" + "".join(_xml_value(str(k), v) for k, v in value.items()) + f"</{tag}>"
    if isinstance(value, (list, tuple)):
        raise BawError(f"`{tag}` is a list; event messages take single values and business objects "
                       f"(pass the full XML with `message` for lists)")
    if isinstance(value, bool):
        return f'<{tag} type="Boolean">{_cdata("true" if value else "false")}</{tag}>'
    if isinstance(value, int):
        return f'<{tag} type="Integer">{_cdata(str(value))}</{tag}>'
    if isinstance(value, float):
        return f'<{tag} type="Decimal">{_cdata(repr(value))}</{tag}>'
    return f'<{tag} type="String">{_cdata("" if value is None else str(value))}</{tag}>'


def _event_message(process_app: str, event: str = "", uca: str = "", snapshot: str = "",
                  params: dict | None = None) -> str:
    """The `<eventmsg>` XML for an undercover agent (UCA) message event."""
    app = _id(process_app, "process_app")
    if not str(event or "").strip() and not str(uca or "").strip():
        raise BawError("give the event name (`event`) or the undercover agent's name (`uca`)")
    attrs = f" processApp={quoteattr(app)}"
    if snapshot:
        attrs += f" snapshot={quoteattr(str(snapshot))}"
    if uca:
        attrs += f" ucaname={quoteattr(str(uca))}"
    xml = f"<eventmsg><event{attrs}>{escape(str(event or ''))}</event>"
    if params:
        xml += "<parameters>" + "".join(
            f"<parameter><key>{escape(str(k))}</key>{_xml_value('value', v)}</parameter>" for k, v in params.items()
        ) + "</parameters>"
    return xml + "</eventmsg>"


@step
def send_message(process_app: str, event: str = "", uca: str = "", snapshot: str = "", params: dict | None = None,
                 message: str = "", settings: str = "baw") -> {"sent": bool, "message": str}:
    """Send an event message to an undercover agent (UCA): starts a process at a message start event, or
    reaches waiting intermediate message events. BAW handles it asynchronously.

    `process_app` is the app's acronym; give the `event` name or the `uca` name (or both); without `snapshot`
    the default snapshot is used for start events, and all active snapshots get intermediate events.
    `params` are the UCA's inputs by name (`{"Input": 5}` for a UCA with a variable); a dict value is sent
    as a business object. Pass a complete `<eventmsg>` XML as `message` to send it as it is.
    """
    xml = str(message or "").strip() or _event_message(process_app, event, uca, snapshot, params)
    data = _call(_client(settings), "POST", "/process", form={"action": "sendMessage", "message": xml})
    sent = bool(data.get("messageSent", True)) if isinstance(data, dict) else True
    log(("sent" if sent else "BAW did not accept") + f" the event message for {process_app or 'the process app'}"
        + (f" `{event or uca}`" if (event or uca) else ""))
    if not sent:
        raise BawError("BAW answered messageSent=false: check the process app, snapshot and event or UCA name")
    return {"sent": sent, "message": xml}


# ---------------------------------------------------------------- Workflow (standard) REST API: /bpm/...
def _named(values: dict | None, what: str) -> list:
    """`{"orderNumber": "5"}` -> `[{"name": "orderNumber", "data": "5"}]`, the shape the API expects."""
    if not values:
        return []
    if not isinstance(values, dict):
        raise BawError(f"{what} must be a dict of variable name -> value")
    return [{"name": str(k), "data": v} for k, v in values.items()]


def _parts(data: bool, actions: bool) -> str:
    return ",".join(p for p, on in (("data", data), ("actions", actions)) if on)


def _variables(obj: dict) -> dict:
    """Variables of a process or task as one dict: the `input`, `output` and `internal` lists of
    `{"name", "data"}` objects (returned with optional_parts=data), merged in that order."""
    out: dict = {}
    for key in ("input", "internal", "output"):
        for x in obj.get(key) or []:
            if isinstance(x, dict) and "name" in x:
                out[str(x["name"])] = x.get("data")
    d = obj.get("data")  # older servers
    if not out and isinstance(d, dict):
        v = d.get("variables")
        out = dict(v if isinstance(v, dict) else d)
    return out


def _by_kind(obj: dict) -> dict:
    return {k: {str(x["name"]): x.get("data") for x in obj.get(k) or [] if isinstance(x, dict) and "name" in x}
            for k in ("input", "output", "internal")}


def _items(body: Any, *keys: str) -> list:
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        for k in keys + ("items", "results"):
            if isinstance(body.get(k), list):
                return body[k]
    return []


def _process_out(p: dict) -> dict:
    return {"process_id": str(p.get("id") or p.get("piid") or ""), "name": str(p.get("name") or ""),
            "state": str(p.get("state") or ""), "model": str(p.get("model") or ""),
            "container": str(p.get("container") or ""), "version": str(p.get("version") or ""),
            "creation_time": str(p.get("creation_time") or ""), "due_date": str(p.get("due_date") or ""),
            "variables": _variables(p), "actions": list(p.get("actions") or []), "process": p}


def _user_task_out(t: dict) -> dict:
    return {"task_id": str(t.get("id") or t.get("tkiid") or ""),
            "name": str(t.get("display_name") or t.get("name") or ""),
            "state": str(t.get("state") or ""), "owner": str(t.get("owner") or ""),
            "process_id": str(t.get("process_id") or t.get("piid") or ""),
            "process_name": str(t.get("process_name") or ""), "due_date": str(t.get("due_date") or ""),
            "variables": _variables(t), "actions": list(t.get("actions") or []), "task": t}


_SUMMARY_P = ("process_id", "name", "state", "model", "container", "version", "creation_time", "due_date")
_SUMMARY_T = ("task_id", "name", "state", "owner", "process_id", "process_name", "due_date")


@step
def start_process(model: str, container: str, inputs: dict | None = None, version: str = "", branch: str = "",
                  with_data: bool = True, settings: str = "baw") -> {
        "process_id": str, "name": str, "state": str, "version": str, "variables": dict, "process": dict}:
    """Start a process (`POST /bpm/processes`; the user must be in a team exposed to start it): `model` is the
    process name, `container` the process app acronym; `inputs` are its input variables by name. Without `version` (a snapshot acronym) the tip of
    `branch` (or the default branch) runs on a Workflow Center, the default snapshot on a Workflow Server."""
    query: dict[str, str] = {"model": _id(model, "model"), "container": _id(container, "container")}
    if version:
        query["version"] = version
    if branch:
        query["branch_name"] = branch
    if with_data:
        query["optional_parts"] = "data"
    body = {"input": _named(inputs, "inputs")} if inputs else None
    p = _call(_client(settings), "POST", "/processes", params=query, json_body=body, standard=True)
    out = _process_out(p)
    log(f"started {container}/{model}: process {out['process_id']} ({out['state'] or 'started'})")
    return {k: out[k] for k in ("process_id", "name", "state", "version", "variables", "process")}


@step
def list_processes(model: str = "", containers: str = "", states: str = "", search: str = "", sort: str = "",
                   size: int = 0, offset: int = 0, settings: str = "baw") -> {"processes": list, "count": int,
                                                                                "next": str}:
    """Process instances (`GET /bpm/processes`; needs a BAW or process app administrator). Filters: `model`,
    comma-separated `containers` (process app acronyms) and `states` (`running`, `finished`, `terminated`,
    `suspended`, `stopped`, `did_not_start`), and `search` (matched anywhere in the model and instance name).
    `sort` is like `creation_time:desc`; `size` and `offset` page through the results (`next` is the URL of
    the next page, if any). A filter that matches nothing gives an empty list, not an error."""
    query = {k: v for k, v in (("model", model), ("containers", containers), ("states", states),
                               ("search_term", search), ("sort", sort)) if v}
    if size and size > 0:
        query["size"] = int(size)
    if offset and offset > 0:
        query["offset"] = str(int(offset))
    body = _call(_client(settings), "GET", "/processes", params=query or None, standard=True)
    items = [{k: _process_out(p)[k] for k in _SUMMARY_P} for p in _items(body, "processes")]
    log(f"{len(items)} process instance(s)")
    return {"processes": items, "count": len(items), "next": str((body or {}).get("next") or "")
            if isinstance(body, dict) else ""}


@step
def get_process_instance(process_id: str, with_data: bool = True, with_actions: bool = False,
                         settings: str = "baw") -> {"process_id": str, "name": str, "state": str, "model": str,
                                                    "container": str, "version": str, "creation_time": str,
                                                    "due_date": str, "variables": dict, "actions": list,
                                                    "process": dict}:
    """A process instance (`GET /bpm/processes/{id}`): `state` is `running`, `finished`, `terminated`,
    `suspended`, `stopped` or `did_not_start`; `variables` merges its input, internal and output variables; with
    `with_actions`, `actions` lists what the user may do (`terminate`, `suspend`, `resume`, `delete`, ...).
    `process_id` looks like `2072.3`."""
    pid = _id(process_id, "process_id")
    parts = _parts(with_data, with_actions)
    p = _call(_client(settings), "GET", f"/processes/{requests.utils.quote(pid)}",
              params={"optional_parts": parts} if parts else None, standard=True)
    out = _process_out(p)
    log(f"process {out['process_id']} `{out['name']}`: {out['state']}")
    return out


@step
def delete_process(process_id: str, settings: str = "baw") -> {"deleted": bool, "process_id": str}:
    """Delete a process instance (`DELETE /bpm/processes/{id}`). This cannot be undone."""
    pid = _id(process_id, "process_id")
    _call(_client(settings), "DELETE", f"/processes/{requests.utils.quote(pid)}", standard=True)
    log(f"deleted process {pid}")
    return {"deleted": True, "process_id": pid}


@step
def list_user_tasks(states: str = "ready", model: str = "", process_id: str = "", sort: str = "", size: int = 0,
                    offset: int = 0, settings: str = "baw") -> {"tasks": list, "count": int, "next": str}:
    """User tasks the user may see (`GET /bpm/user-tasks`): by default the unclaimed (`ready`) ones; also
    `claimed`, `completed`, `terminated`, `suspended`, comma-separated. Filter by process `model` or one
    `process_id`; `sort` is like `due_date:asc`; `size` and `offset` page through them.
    Each item has `task_id`, `name`, `state`, `owner`, `process_id`, `process_name`, `due_date`."""
    query = {k: v for k, v in (("states", states), ("model", model), ("process_id", process_id),
                               ("sort", sort)) if v}
    if size and size > 0:
        query["size"] = int(size)
    if offset and offset > 0:
        query["offset"] = str(int(offset))
    body = _call(_client(settings), "GET", "/user-tasks", params=query or None, standard=True)
    items = [{k: _user_task_out(t)[k] for k in _SUMMARY_T} for t in _items(body, "user_task_instances")]
    log(f"{len(items)} user task(s)" + (f" ({states})" if states else ""))
    return {"tasks": items, "count": len(items), "next": str((body or {}).get("next") or "")
            if isinstance(body, dict) else ""}


@step
def get_user_task(task_id: str, with_data: bool = True, with_actions: bool = True, settings: str = "baw") -> {
        "task_id": str, "name": str, "state": str, "owner": str, "process_id": str, "process_name": str,
        "due_date": str, "variables": dict, "actions": list, "task": dict}:
    """A user task (`GET /bpm/user-tasks/{id}`): `state` is `ready`, `claimed`, `completed`, `terminated` or
    `suspended`; `variables` merges its input, internal and output variables; `actions` says what the user may
    do (`claim`, `complete`, `assign`, `fail`, ...). `task_id` looks like `2078.3`."""
    tid = _id(task_id, "task_id")
    parts = _parts(with_data, with_actions)
    t = _call(_client(settings), "GET", f"/user-tasks/{requests.utils.quote(tid)}",
              params={"optional_parts": parts} if parts else None, standard=True)
    out = _user_task_out(t)
    log(f"user task {out['task_id']} `{out['name']}`: {out['state']}")
    return out


@step
def claim_user_task(task_id: str, settings: str = "baw") -> {"task_id": str, "state": str, "owner": str,
                                                             "variables": dict, "task": dict}:
    """Claim a user task for the calling user (`POST /bpm/user-tasks/{id}/claim`); returns its owner and the
    variables that are set."""
    tid = _id(task_id, "task_id")
    t = _call(_client(settings), "POST", f"/user-tasks/{requests.utils.quote(tid)}/claim",
              params={"optional_parts": "data"}, standard=True)
    out = _user_task_out(t)
    log(f"claimed user task {tid}: {out['state']}, owner {out['owner'] or '?'}")
    return {k: out[k] for k in ("task_id", "state", "owner", "variables", "task")}


@step
def complete_user_task(task_id: str, outputs: dict | None = None, settings: str = "baw") -> {
        "task_id": str, "state": str, "variables": dict, "task": dict}:
    """Complete a claimed user task (`POST /bpm/user-tasks/{id}/complete`), passing its output variables by
    name (`{"inStock": "Yes", "address": {"city": "Utrecht"}}`)."""
    tid = _id(task_id, "task_id")
    t = _call(_client(settings), "POST", f"/user-tasks/{requests.utils.quote(tid)}/complete",
              json_body={"output": _named(outputs, "outputs")}, standard=True)
    out = _user_task_out(t)
    log(f"completed user task {tid}: {out['state'] or 'done'}")
    return {k: out[k] for k in ("task_id", "state", "variables", "task")}


@step
def fail_user_task(task_id: str, code: str, data: Any = None, settings: str = "baw") -> {
        "task_id": str, "state": str, "task": dict}:
    """End a user task with an error (`POST /bpm/user-tasks/{id}/fail`). The task's service needs an end
    error event with the same `code`; `data` is sent as the error data (a dict becomes JSON text)."""
    tid = _id(task_id, "task_id")
    payload: dict[str, Any] = {"code": _id(code, "code")}
    if data is not None:
        payload["data"] = data if isinstance(data, str) else json.dumps(data, default=str)
    t = _call(_client(settings), "POST", f"/user-tasks/{requests.utils.quote(tid)}/fail", json_body=payload,
              standard=True)
    out = _user_task_out(t if isinstance(t, dict) else {})
    log(f"failed user task {tid} with `{code}`")
    return {"task_id": out["task_id"] or tid, "state": out["state"], "task": out["task"]}
