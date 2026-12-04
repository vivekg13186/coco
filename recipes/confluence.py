"""Confluence: update a page's content, found by its title and space.

Works with Confluence Cloud (REST API v2) and Confluence Server / Data Center (REST API v1).

Settings come from the run environment, under `confluence`:

    {
      "confluence": {
        "base_url": "https://your-site.atlassian.net",
        "email": "you@example.com",
        "token": "<API token>"
      }
    }

- Cloud: `email` + an API token (https://id.atlassian.com/manage-profile/security/api-tokens).
- Server / Data Center: `base_url` with its context path (e.g. https://wiki.example.com/confluence) and a
  personal access token as `token` (no `email`), or `username` + `password`.
- Optional: `"api": "cloud"` or `"server"` when it can't be told from the URL (`*.atlassian.net` is Cloud),
  `"timeout"` in seconds (default 30), `"verify_ssl": false` for self-signed certificates.

Use another environment key with `settings="confluence_prod"` to talk to more than one Confluence.
"""
from typing import Any

import requests

from coco import step, log, env

ICON = "pi pi-book"
COLOR = "#1868db"

API_HEADERS = {"Accept": "application/json", "Content-Type": "application/json"}


class ConfluenceError(Exception):
    """A Confluence request failed; the message includes Confluence's own reason."""


def _settings(key: str) -> dict:
    cfg = env.get(key)
    if not cfg:
        if not len(env):
            raise ConfluenceError(f"this run has no environment, so there are no `{key}` settings: choose the "
                                  f"environment that holds them when you start the run (or make it the default)")
        raise ConfluenceError(f"the run environment has no `{key}` settings (its keys: "
                              f"{', '.join(sorted(env)) or 'none'}): add base_url and token (and email for Cloud)")
    cfg = dict(cfg.to_dict() if hasattr(cfg, "to_dict") else cfg)
    if not cfg.get("base_url"):
        raise ConfluenceError(f"`{key}.base_url` is missing")
    base = str(cfg["base_url"]).rstrip("/")
    api = cfg.get("api") or ("cloud" if ".atlassian.net" in base else "server")
    if api not in ("cloud", "server"):
        raise ConfluenceError(f"`{key}.api` must be \"cloud\" or \"server\", got {api!r}")
    if api == "cloud" and base.endswith("/wiki"):
        base = base[: -len("/wiki")]
    cfg.update(base_url=base, api=api)
    return cfg


def _session(cfg: dict) -> requests.Session:
    s = requests.Session()
    s.headers.update(API_HEADERS)
    s.verify = cfg.get("verify_ssl", True)
    if cfg.get("email") and cfg.get("token"):
        s.auth = (cfg["email"], cfg["token"])
    elif cfg.get("username") and cfg.get("password"):
        s.auth = (cfg["username"], cfg["password"])
    elif cfg.get("token"):
        s.headers["Authorization"] = f"Bearer {cfg['token']}"
    else:
        raise ConfluenceError("no credentials: set `token` (+ `email` for Cloud), or `username` and `password`")
    return s


def _call(s: requests.Session, cfg: dict, method: str, url: str, **kw: Any) -> dict:
    try:
        r = s.request(method, url, timeout=cfg.get("timeout", 30), **kw)
    except requests.RequestException as e:
        raise ConfluenceError(f"{method} {url} failed: {e}") from None
    if r.status_code >= 400:
        detail = r.text[:500]
        try:
            body = r.json()
            detail = (body.get("message") or "; ".join(
                (e.get("title") or "") + (f": {e['detail']}" if e.get("detail") else "") for e in body.get("errors", [])
            ) or detail)
        except ValueError:
            pass
        hint = {401: " (check the email and token)", 403: " (the user may not have permission)"}.get(r.status_code, "")
        raise ConfluenceError(f"{method} {url} -> {r.status_code}{hint}: {detail}")
    return r.json() if r.content else {}


# ---------------------------------------------------------------- Cloud (REST v2)
def _cloud_space_id(s, cfg, space: str) -> str:
    data = _call(s, cfg, "GET", f"{cfg['base_url']}/wiki/api/v2/spaces", params={"keys": space, "limit": 1})
    results = data.get("results") or []
    if not results:
        raise ConfluenceError(f"no space with key `{space}` (or no access to it)")
    return str(results[0]["id"])


def _cloud_find(s, cfg, space_id: str, title: str) -> dict | None:
    data = _call(s, cfg, "GET", f"{cfg['base_url']}/wiki/api/v2/pages",
                 params={"space-id": space_id, "title": title, "status": "current", "limit": 1})
    results = data.get("results") or []
    if not results:
        return None
    page_id = results[0]["id"]
    return _call(s, cfg, "GET", f"{cfg['base_url']}/wiki/api/v2/pages/{page_id}")


def _cloud_url(cfg, page: dict) -> str:
    links = page.get("_links") or {}
    base = links.get("base") or f"{cfg['base_url']}/wiki"
    return base + links["webui"] if links.get("webui") else f"{base}/pages/{page.get('id')}"


def _cloud_update(s, cfg, page: dict, title: str, html: str, message: str) -> dict:
    body = {"id": str(page["id"]), "status": "current", "title": title,
            "body": {"representation": "storage", "value": html},
            "version": {"number": int(page["version"]["number"]) + 1, "message": message}}
    return _call(s, cfg, "PUT", f"{cfg['base_url']}/wiki/api/v2/pages/{page['id']}", json=body)


def _cloud_create(s, cfg, space_id: str, title: str, html: str, parent_id: str | None) -> dict:
    body: dict[str, Any] = {"spaceId": space_id, "status": "current", "title": title,
                            "body": {"representation": "storage", "value": html}}
    if parent_id:
        body["parentId"] = parent_id
    return _call(s, cfg, "POST", f"{cfg['base_url']}/wiki/api/v2/pages", json=body)


# ---------------------------------------------------------------- Server / Data Center (REST v1)
def _server_find(s, cfg, space: str, title: str) -> dict | None:
    data = _call(s, cfg, "GET", f"{cfg['base_url']}/rest/api/content",
                 params={"spaceKey": space, "title": title, "type": "page", "expand": "version", "limit": 1})
    results = data.get("results") or []
    return results[0] if results else None


def _server_url(cfg, page: dict) -> str:
    links = page.get("_links") or {}
    base = links.get("base") or cfg["base_url"]
    return base + links["webui"] if links.get("webui") else f"{base}/pages/viewpage.action?pageId={page.get('id')}"


def _server_update(s, cfg, page: dict, space: str, title: str, html: str, message: str) -> dict:
    body = {"id": str(page["id"]), "type": "page", "title": title, "space": {"key": space},
            "body": {"storage": {"value": html, "representation": "storage"}},
            "version": {"number": int(page["version"]["number"]) + 1, "message": message}}
    return _call(s, cfg, "PUT", f"{cfg['base_url']}/rest/api/content/{page['id']}", json=body)


def _server_create(s, cfg, space: str, title: str, html: str, parent_id: str | None) -> dict:
    body: dict[str, Any] = {"type": "page", "title": title, "space": {"key": space},
                            "body": {"storage": {"value": html, "representation": "storage"}}}
    if parent_id:
        body["ancestors"] = [{"id": str(parent_id)}]
    return _call(s, cfg, "POST", f"{cfg['base_url']}/rest/api/content", json=body)


def _version(page: dict) -> int:
    return int((page.get("version") or {}).get("number") or 1)


@step
def update_page(title: str, space: str, html: str, create_if_missing: bool = False, message: str = "",
                parent_id: str = "", settings: str = "confluence") -> {"id": str, "version": int, "url": str,
                                                                       "created": bool}:
    """Replace the content of the page `title` in the space with key `space` with `html`.

    `html` is Confluence storage format: XHTML such as `<h1>Title</h1><p>Text</p>`, plus Confluence macros.
    The page keeps its title; its version goes up by one, with `message` as the version comment.
    When the page doesn't exist, the step fails, unless `create_if_missing` is True: then it creates the
    page (under `parent_id` when given). Settings come from `env[settings]` (see the recipe's description).
    """
    if not title.strip():
        raise ConfluenceError("the page title is empty")
    if not space.strip():
        raise ConfluenceError("the space key is empty")
    cfg = _settings(settings)
    s = _session(cfg)
    log("confluence", cfg["api"], "·", f"{space} / {title}", "·", len(html), "characters")

    for attempt in (1, 2):  # a second try when someone else saved the page in between (version conflict)
        try:
            if cfg["api"] == "cloud":
                space_id = _cloud_space_id(s, cfg, space)
                page = _cloud_find(s, cfg, space_id, title)
                if page is None:
                    if not create_if_missing:
                        raise ConfluenceError(f"no page titled `{title}` in space `{space}`")
                    created = _cloud_create(s, cfg, space_id, title, html, parent_id or None)
                    log("created page", created.get("id"))
                    return {"id": str(created["id"]), "version": _version(created), "url": _cloud_url(cfg, created),
                            "created": True}
                updated = _cloud_update(s, cfg, page, title, html, message)
                url = _cloud_url(cfg, updated if updated.get("_links") else page)
            else:
                page = _server_find(s, cfg, space, title)
                if page is None:
                    if not create_if_missing:
                        raise ConfluenceError(f"no page titled `{title}` in space `{space}`")
                    created = _server_create(s, cfg, space, title, html, parent_id or None)
                    log("created page", created.get("id"))
                    return {"id": str(created["id"]), "version": _version(created), "url": _server_url(cfg, created),
                            "created": True}
                updated = _server_update(s, cfg, page, space, title, html, message)
                url = _server_url(cfg, updated if updated.get("_links") else page)
            version = _version(updated) if updated.get("version") else _version(page) + 1
            log("updated page", page["id"], "to version", version)
            return {"id": str(page["id"]), "version": version, "url": url, "created": False}
        except ConfluenceError as e:
            if attempt == 1 and " -> 409" in str(e):
                log("version conflict, trying again", level="warning")
                continue
            raise
    raise ConfluenceError("could not update the page")  # pragma: no cover
