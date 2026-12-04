"""HTTP inspector: every request a step makes with `requests` becomes an `http` run event.

The event holds the method, URL, request and response headers and bodies, status, timing and any error, so a run
shows each call like a browser's network panel. Secrets are masked before anything is stored: Authorization,
cookies and CSRF tokens in headers; query parameters, JSON fields and form fields whose names look secret
(password, token, api_key, secret, ...). Bodies are cut at `COCO_HTTP_BODY_LIMIT` characters (default 32000);
binary and streamed bodies are described, not stored. `COCO_HTTP_CAPTURE=0` turns capture off.

Only calls made while a step runs are captured; the engine's own HTTP traffic is not.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .dsl import _local

SECRET_HEADERS = {"authorization", "proxy-authorization", "cookie", "set-cookie", "bpmcsrftoken", "x-api-key",
                  "x-auth-token", "x-csrf-token", "x-xsrf-token", "api-key", "apikey"}
SECRET_NAME = re.compile(r"pass(word)?|passwd|secret|token|api[_-]?key|apikey|^auth$|authorization|credential|"
                         r"session[_-]?id|cookie|private[_-]?key", re.I)
TEXT_TYPES = ("json", "xml", "text", "javascript", "x-www-form-urlencoded", "html", "csv", "yaml")
MASK = "***"

_installed = False


def enabled() -> bool:
    return os.environ.get("COCO_HTTP_CAPTURE", "1").strip().lower() not in ("0", "false", "no", "off")


def body_limit() -> int:
    try:
        return max(256, int(os.environ.get("COCO_HTTP_BODY_LIMIT", "32000")))
    except ValueError:
        return 32000


# ---------------------------------------------------------------- masking
def mask_header(name: str, value: str) -> str:
    if name.lower() not in SECRET_HEADERS and not SECRET_NAME.search(name):
        return value
    scheme, _, rest = str(value).partition(" ")
    if rest and name.lower() in ("authorization", "proxy-authorization"):
        return f"{scheme} {MASK}"
    return MASK


def mask_headers(headers: Any) -> dict[str, str]:
    return {str(k): mask_header(str(k), str(v)) for k, v in (headers or {}).items()}


def mask_data(value: Any) -> Any:
    """JSON-like data with secret-looking fields replaced."""
    if isinstance(value, dict):
        return {k: (MASK if isinstance(k, str) and SECRET_NAME.search(k) and v not in (None, "", False)
                    else mask_data(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_data(v) for v in value]
    return value


def mask_url(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if not parts.query:
        return url
    pairs = [(k, MASK if SECRET_NAME.search(k) and v else v) for k, v in parse_qsl(parts.query, keep_blank_values=True)]
    netloc = parts.netloc.split("@")[-1] if "@" in parts.netloc else parts.netloc  # drop user:password@
    return urlunsplit((parts.scheme, netloc, parts.path, urlencode(pairs, safe="@:/,|*"), parts.fragment))


def _is_text(content_type: str) -> bool:
    ct = (content_type or "").lower()
    return not ct or any(t in ct for t in TEXT_TYPES)


def describe_body(body: Any, content_type: str, limit: int) -> dict[str, Any]:
    """`{"text": ..., "size": n, "truncated": bool}` or `{"note": "...", "size": n}` for binary bodies."""
    if body is None or body == b"" or body == "":
        return {"size": 0}
    if hasattr(body, "read") or (not isinstance(body, (bytes, str)) and hasattr(body, "__iter__")):
        return {"note": "streamed body (not captured)"}
    raw = body if isinstance(body, bytes) else str(body).encode("utf-8", "replace")
    size = len(raw)
    if not _is_text(content_type):
        return {"note": f"{content_type or 'binary'} body", "size": size}
    text = raw.decode("utf-8", "replace")
    ct = (content_type or "").lower()
    try:
        if "json" in ct or text.lstrip()[:1] in ("{", "["):
            text = json.dumps(mask_data(json.loads(text)), ensure_ascii=False, indent=2)
        elif "x-www-form-urlencoded" in ct:
            pairs = parse_qsl(text, keep_blank_values=True)
            text = urlencode([(k, MASK if SECRET_NAME.search(k) and v else v) for k, v in pairs], safe="*")
    except ValueError:
        pass
    out: dict[str, Any] = {"text": text[:limit], "size": size}
    if len(text) > limit:
        out["truncated"] = True
    return out


# ---------------------------------------------------------------- capture
def install() -> None:
    """Wrap `requests.Session.send` once (every `requests.get/post/...` goes through it)."""
    global _installed
    if _installed:
        return
    try:
        import requests
    except ImportError:  # requests is a dependency, but steps may run without it in odd setups
        return
    original = requests.Session.send

    def send(self, request, **kwargs):
        ctx = getattr(_local, "ctx", None)
        if ctx is None or getattr(_local, "emitting", False) or getattr(_local, "in_http", False) or not enabled():
            return original(self, request, **kwargs)
        _local.in_http = True
        t0 = time.perf_counter()
        try:
            try:
                response = original(self, request, **kwargs)
            except Exception as e:  # noqa: BLE001 - recorded, then re-raised unchanged
                _emit(ctx, request, None, kwargs, t0, error=f"{type(e).__name__}: {e}")
                raise
            _emit(ctx, request, response, kwargs, t0)
            return response
        finally:
            _local.in_http = False

    send.__wrapped__ = original  # type: ignore[attr-defined]
    requests.Session.send = send
    _installed = True


def _emit(ctx: Any, request: Any, response: Any, kwargs: dict, t0: float, error: str | None = None) -> None:
    try:
        limit = body_limit()
        req_headers = dict(request.headers or {})
        payload: dict[str, Any] = {
            "method": request.method,
            "url": mask_url(request.url),
            "request_headers": mask_headers(req_headers),
            "request_body": describe_body(request.body, req_headers.get("Content-Type", ""), limit),
            "duration_ms": int((time.perf_counter() - t0) * 1000),
        }
        if response is not None:
            resp_headers = dict(response.headers or {})
            payload.update(status=response.status_code, reason=response.reason or "",
                           response_headers=mask_headers(resp_headers))
            if kwargs.get("stream"):
                payload["response_body"] = {"note": "streamed response (not captured)",
                                            "size": int(resp_headers.get("Content-Length") or 0) or None}
            else:
                payload["response_body"] = describe_body(response.content, resp_headers.get("Content-Type", ""),
                                                         limit)
            if response.url and response.url != request.url:
                payload["final_url"] = mask_url(response.url)
        if error:
            payload["error"] = error
        ctx._ex.emit("http", ctx.path, ctx.step, **payload)
    except Exception:  # noqa: BLE001 - the inspector must never break the step
        pass
