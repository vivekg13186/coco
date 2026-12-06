"""The scrape recipe against a small local shop with three pages."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import coco

PAGES = {
    1: [("Tea", "3.50", "/p/tea"), ("Coffee", "4.00", "/p/coffee")],
    2: [("Cocoa", "2.75", "/p/cocoa")],
    3: [("Water", "1.00", "https://other.example/p/water")],
}


def page(n: int, style: str) -> str:
    items = "".join(f'<article class="product"><h2><a href="{u}" title="{t}">{t}</a></h2>'
                    f'<span class="price">€ {p}</span><span class="tag">hot</span><span class="tag">new</span>'
                    f'</article>' for t, p, u in PAGES[n])
    nxt = ""
    if n < 3:
        nxt = {"rel": f'<link rel="next" href="/shop?page={n + 1}">',
               "text": f'<a href="/shop?page={n + 1}">Next ›</a>',
               "custom": f'<li class="pager-forward"><a data-href="/shop?page={n + 1}" href="#">→</a></li>'}[style]
    return (f"<html><head><title>Shop page {n}</title>{nxt if style == 'rel' else ''}</head><body>"
            f'<h1>Shop</h1><img class="logo" src="/img/logo.png">{items}<ul>{nxt if style != "rel" else ""}</ul>'
            f"</body></html>")


class Handler(BaseHTTPRequestHandler):
    style = "rel"
    hits: list = []

    def do_GET(self):
        Handler.hits.append(self.path)
        if self.path == "/robots.txt":
            body, code = b"User-agent: *\nDisallow: /private\n", 200
        elif self.path.startswith("/shop"):
            n = int(self.path.split("page=")[1]) if "page=" in self.path else 1
            body, code = page(n, Handler.style).encode(), 200
        elif self.path == "/old":
            self.send_response(301)
            self.send_header("Location", "/shop?page=2")
            self.end_headers()
            return
        else:
            body, code = b"<h1>not here</h1>", 404
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def site(monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    Handler.style = "rel"
    Handler.hits = []
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


ENV = {"scrape": {"delay": 0}}

CRAWL = '''
from coco import flow
from recipes import scrape

@flow
def shop(start: str, next_selector: str = "", max_pages: int = 10) -> dict:
    url = start
    rows = []
    pages = 0
    for i in range(max_pages):
        if not url:
            break
        p = scrape.scrape_page(url, "article.product",
                               {"name": "h2 a@title", "price": ".price", "link": "h2 a@href", "tags": ".tag[]"},
                               next_selector)
        rows = rows + p["items"]
        pages = pages + 1
        url = p["next_url"]
    return {"rows": rows, "pages": pages}
'''


def crawl(site, style, next_selector=""):
    Handler.style = style
    res = coco.compile(CRAWL, "shop.coco", name="shop").run(
        "shop", {"start": site + "/shop", "next_selector": next_selector}, env=ENV)
    assert res.ok, res.error
    return res.output["result"]


@pytest.mark.parametrize("style,selector", [("rel", ""), ("text", ""), ("custom", "li.pager-forward a@data-href")])
def test_walks_every_page_and_extracts_items(site, style, selector):
    out = crawl(site, style, selector)
    assert out["pages"] == 3
    assert [r["name"] for r in out["rows"]] == ["Tea", "Coffee", "Cocoa", "Water"]
    assert out["rows"][0] == {"name": "Tea", "price": "€ 3.50", "link": f"{site}/p/tea", "tags": ["hot", "new"]}
    assert out["rows"][3]["link"] == "https://other.example/p/water"


def test_fetch_then_read_one_page_several_ways(site):
    src = '''
from coco import flow
from recipes import scrape

@flow
def look(url: str) -> dict:
    page = scrape.fetch_page(url)
    found = scrape.extract(page["html"], {"heading": "h1", "logo": "img.logo@src", "missing": ".nope",
                                         "prices": ".price[]"}, page["url"])
    links = scrape.find_links(page["html"], page["url"], "article a", "/p/", True)
    nxt = scrape.next_page(page["html"], page["url"])
    items = scrape.extract_items(page["html"], "article", {"name": "h2", "html": "h2@html"})
    return {"page": page["title"], "final": page["url"], "info": found, "links": links["links"], "next": nxt,
            "items": items["items"]}
'''
    res = coco.compile(src, "look.coco", name="look").run("look", {"url": site + "/old"}, env=ENV)
    assert res.ok, res.error
    out = res.output["result"]
    assert out["page"] == "Shop page 2" and out["final"] == site + "/shop?page=2"  # followed the redirect
    assert out["info"] == {"heading": "Shop", "logo": f"{site}/img/logo.png", "missing": None, "prices": ["€ 2.75"]}
    assert out["links"] == [f"{site}/p/cocoa"]
    assert out["next"] == {"next_url": f"{site}/shop?page=3", "has_next": True}
    assert out["items"][0]["html"].startswith('<a href="/p/cocoa"')
    # the page was fetched once; robots.txt once
    assert Handler.hits.count("/robots.txt") == 1


def test_robots_errors_and_bad_selectors(site):
    def one(url, fields='{"h": "h1"}', env=ENV):
        src = ("from coco import flow\nfrom recipes import scrape\n\n@flow\ndef f(url: str) -> dict:\n"
               f"    p = scrape.scrape_page(url, \"\", {fields})\n    return p\n")
        return coco.compile(src, "f.coco", name="f").run("f", {"url": url}, env=env)

    res = one(site + "/private/x")
    assert res.status == "failed" and "robots.txt" in res.error["message"]
    res = one(site + "/private/x", env={"scrape": {"delay": 0, "respect_robots": False}})
    assert "404" in res.error["message"]
    res = one(site + "/shop", fields='{"h": "h1[["}')
    assert "bad CSS selector" in res.error["message"]
    res = one("ftp://x")
    assert "not an http(s) URL" in res.error["message"]
    res = one(site + "/shop")
    assert res.ok and res.output["result"]["data"] == {"h": "Shop"}
    assert any(e.type == "http" for e in res.events)  # visible in the Network tab
