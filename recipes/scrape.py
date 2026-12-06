"""Web scraping: fetch pages, pull data out with CSS selectors, and follow "next" links.

Selectors are CSS (as in the browser's dev tools), with two additions:

- `selector@attr` takes an attribute instead of the text: `a.title@href`, `img@src`. Link attributes (`href`,
  `src`, `action`, ...) come back as absolute URLs.
- a trailing `[]` takes every match as a list instead of the first: `li.tag[]`, `a@href[]`.
- `@html` gives the element's inner HTML, `@outer` its full HTML.

A flow that walks through pages (flows have no `while`, so loop over a page limit and stop when there is no next
page):

    from coco import flow, log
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

Settings are optional, from the run environment under `scrape`:

    { "scrape": { "user_agent": "coco-bot (you@example.com)", "delay": 1.0, "timeout": 30,
                  "headers": {"Accept-Language": "en"}, "respect_robots": true } }

- `delay`: seconds to wait between requests to the same host (default 1), to be polite.
- `respect_robots`: check the site's robots.txt before fetching (default true); a disallowed page fails the step.
- Every request shows in the run's Network tab.

Only scrape sites whose terms allow it, and keep the rate low.
"""
import re
import time
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from coco import step, log, env

ICON = "pi pi-globe"
COLOR = "#7c3aed"

URL_ATTRS = {"href", "src", "action", "data-src", "data-href", "poster", "srcset"}
NEXT_WORDS = r"^\s*(next|next page|older|more|›|»|→|>|volgende|weiter|suivant|siguiente)\s*[›»→>]?\s*$"


class ScrapeError(Exception):
    """A page could not be fetched or read; the message says why."""


# ---------------------------------------------------------------- fetching
def _settings(key: str) -> dict:
    cfg = env.get(key) or {}
    return dict(cfg.to_dict() if hasattr(cfg, "to_dict") else cfg)


_last_hit: dict[str, float] = {}
_robots: dict[str, Any] = {}


def _polite_wait(url: str, delay: float) -> None:
    host = urlsplit(url).netloc
    wait = _last_hit.get(host, 0) + delay - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    _last_hit[host] = time.monotonic()


def _allowed(url: str, agent: str, session: requests.Session, timeout: float) -> bool:
    parts = urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}"
    if root not in _robots:
        rp = RobotFileParser()
        try:
            r = session.get(root + "/robots.txt", timeout=timeout)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except requests.RequestException:
            rp.parse([])
        _robots[root] = rp
    return _robots[root].can_fetch(agent, url)


def _fetch(url: str, settings: str, method: str = "GET", data: dict | None = None) -> requests.Response:
    target = str(url or "").strip()
    if not target.startswith(("http://", "https://")):
        raise ScrapeError(f"not an http(s) URL: {target!r}")
    cfg = _settings(settings)
    agent = str(cfg.get("user_agent") or "Mozilla/5.0 (compatible; coco-scraper/1.0)")
    timeout = float(cfg.get("timeout", 30))
    s = requests.Session()
    s.headers.update({"User-Agent": agent, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                      **{str(k): str(v) for k, v in (cfg.get("headers") or {}).items()}})
    if cfg.get("respect_robots", True) and not _allowed(target, agent, s, timeout):
        raise ScrapeError(f"robots.txt of {urlsplit(target).netloc} does not allow fetching {target} "
                          f"(set scrape.respect_robots to false only if you may scrape it anyway)")
    _polite_wait(target, float(cfg.get("delay", 1.0)))
    try:
        r = s.request(method, target, data=data, timeout=timeout)
    except requests.RequestException as e:
        raise ScrapeError(f"{method} {target} failed: {e}") from None
    if r.status_code >= 400:
        raise ScrapeError(f"{method} {target} -> {r.status_code} {r.reason}")
    return r


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html or "", "html.parser")


# ---------------------------------------------------------------- extracting
def _parse_selector(spec: str) -> tuple[str, str | None, bool]:
    """`"a.title@href[]"` -> ("a.title", "href", True)."""
    text = str(spec).strip()
    many = text.endswith("[]")
    if many:
        text = text[:-2].rstrip()
    attr = None
    m = re.search(r"@([\w:-]+)$", text)
    if m:
        attr = m.group(1)
        text = text[: m.start()].rstrip()
    return text, attr, many


def _value(el: Any, attr: str | None, base_url: str) -> Any:
    if attr is None:
        return " ".join(el.get_text(" ", strip=True).split())
    if attr == "html":
        return el.decode_contents().strip()
    if attr == "outer":
        return str(el)
    v = el.get(attr)
    if isinstance(v, list):
        v = " ".join(v)
    if v is None:
        return None
    v = str(v).strip()
    if attr in URL_ATTRS and base_url and attr != "srcset":
        v = urljoin(base_url, v)
    return v


def _select(root: Any, spec: str, base_url: str) -> Any:
    css, attr, many = _parse_selector(spec)
    try:
        els = root.select(css) if css else [root]
    except Exception as e:  # soupsieve raises its own error types
        raise ScrapeError(f"bad CSS selector {css!r}: {e}") from None
    if many:
        return [v for v in (_value(e, attr, base_url) for e in els) if v not in (None, "")]
    return _value(els[0], attr, base_url) if els else None


def _fields(root: Any, fields: dict, base_url: str) -> dict:
    if not isinstance(fields, dict) or not fields:
        raise ScrapeError("fields must be a dict of name -> CSS selector, e.g. {\"title\": \"h1\"}")
    return {str(k): _select(root, str(v), base_url) for k, v in fields.items()}


def _next_url(soup: BeautifulSoup, base_url: str, selector: str = "") -> str:
    """The next page's URL: from `selector`, else rel="next", else a link that says Next / › / »."""
    if selector:
        css, attr, _ = _parse_selector(selector)
        el = soup.select_one(css)
        if el is None:
            return ""
        href = el.get(attr or "href")
        return urljoin(base_url, str(href)) if href else ""
    el = soup.select_one('link[rel~="next"][href], a[rel~="next"][href]')
    if el is None:
        for a in soup.select("a[href]"):
            label = " ".join([a.get_text(" ", strip=True), a.get("aria-label") or "", a.get("title") or ""]).strip()
            classes = " ".join(a.get("class") or []) + " " + " ".join((a.parent.get("class") or []) if a.parent else [])
            if re.match(NEXT_WORDS, a.get_text(" ", strip=True) or "", re.I) or re.search(r"\bnext\b", label, re.I) \
                    or re.search(r"\bnext\b", classes, re.I):
                el = a
                break
    if el is None:
        return ""
    href = str(el.get("href") or "").strip()
    if not href or href.startswith(("#", "javascript:")):
        return ""
    return urljoin(base_url, href)


# ---------------------------------------------------------------- steps
@step
def fetch_page(url: str, settings: str = "scrape") -> {"url": str, "status": int, "title": str, "html": str}:
    """Download a page. `url` is the final URL after redirects; `html` the page source (pass it to extract,
    extract_items, find_links or next_page to read several things from one download)."""
    r = _fetch(url, settings)
    r.encoding = r.encoding or r.apparent_encoding
    html = r.text
    title = _soup(html).title
    out = {"url": r.url, "status": r.status_code, "title": title.get_text(strip=True) if title else "", "html": html}
    log(f"fetched {r.url} ({r.status_code}, {len(html)} characters)")
    return out


@step
def extract(html: str, fields: dict, base_url: str = "") -> dict:
    """Values from a page by CSS selector: `fields` maps names to selectors, e.g.
    `{"title": "h1", "price": ".price", "image": "img.main@src", "tags": ".tag[]"}`. Missing ones are None.
    Give `base_url` (the page URL) to make links absolute."""
    data = _fields(_soup(html), fields, base_url)
    log(f"extracted {sum(1 for v in data.values() if v not in (None, [], ''))}/{len(data)} field(s)")
    return data


@step
def extract_items(html: str, item: str, fields: dict, base_url: str = "") -> {"items": list, "count": int}:
    """Repeated things on a page (products, rows, search results): `item` selects each one, and `fields`
    are selectors inside it, e.g. item `"article.product"`, fields `{"name": "h2", "url": "a@href"}`.
    An empty field selector (`""`) takes the item itself."""
    soup = _soup(html)
    try:
        els = soup.select(item)
    except Exception as e:
        raise ScrapeError(f"bad CSS selector {item!r}: {e}") from None
    items = [_fields(el, fields, base_url) for el in els]
    log(f"{len(items)} item(s) matched `{item}`")
    return {"items": items, "count": len(items)}


@step
def next_page(html: str, base_url: str, selector: str = "") -> {"next_url": str, "has_next": bool}:
    """The URL of the next page, or "" on the last one. With `selector` (e.g. `"li.next a"` or
    `"a.pager@data-href"`) that link is used; otherwise rel="next", or a link reading Next / › / »."""
    url = _next_url(_soup(html), base_url, selector)
    log(f"next page: {url or 'none'}")
    return {"next_url": url, "has_next": bool(url)}


@step
def find_links(html: str, base_url: str, selector: str = "a", pattern: str = "", same_site: bool = False) -> {
        "links": list, "count": int}:
    """Absolute, de-duplicated link URLs from `selector` (default every `a`), keeping only those matching the
    regex `pattern` (for example `"/product/\\d+"`), and only this site's with `same_site`."""
    soup = _soup(html)
    host = urlsplit(base_url).netloc
    seen: list[str] = []
    try:
        rx = re.compile(pattern) if pattern else None
    except re.error as e:
        raise ScrapeError(f"bad pattern {pattern!r}: {e}") from None
    for el in soup.select(selector):
        href = el.get("href") or el.get("src")
        if not href or str(href).startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        url = urljoin(base_url, str(href)).split("#")[0]
        if rx and not rx.search(url):
            continue
        if same_site and urlsplit(url).netloc != host:
            continue
        if url not in seen:
            seen.append(url)
    log(f"{len(seen)} link(s)")
    return {"links": seen, "count": len(seen)}


@step
def scrape_page(url: str, item: str = "", fields: dict | None = None, next_selector: str = "",
                settings: str = "scrape") -> {"url": str, "title": str, "items": list, "data": dict, "next_url": str}:
    """Fetch a page and read it in one step. With `item`, `items` holds one dict of `fields` per match;
    without it, `data` holds `fields` read once from the whole page. `next_url` is the next page ("" on the
    last), found with `next_selector` or automatically. Loop on it to walk through pages."""
    r = _fetch(url, settings)
    r.encoding = r.encoding or r.apparent_encoding
    base = r.url
    soup = _soup(r.text)
    items: list = []
    data: dict = {}
    if fields:
        if item:
            items = [_fields(el, fields, base) for el in soup.select(item)]
        else:
            data = _fields(soup, fields, base)
    nxt = _next_url(soup, base, next_selector)
    title = soup.title.get_text(strip=True) if soup.title else ""
    log(f"{base}: {len(items) if item else len(data)} {'item(s)' if item else 'field(s)'}, next: {nxt or 'none'}")
    return {"url": base, "title": title, "items": items, "data": data, "next_url": nxt}
