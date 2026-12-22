"""Browser view: render /piwebapi JSON as HTML with clickable links, like the real PI Web API.

Only GET/HEAD requests whose Accept header asks for text/html (a browser) are affected;
programmatic clients (Accept */* or application/json) keep getting plain JSON.
"""
from __future__ import annotations

import html
import json

from fastapi import FastAPI, Request
from starlette.responses import Response

_INDENT = "    "
_STYLE = """
body { font-family: Consolas, 'Courier New', monospace; font-size: 13px; margin: 16px; color: #222; background: #fff; }
pre { margin: 0; white-space: pre-wrap; word-break: break-all; }
.k { color: #881391; } .s { color: #1a1aa6; } .n { color: #1c00cf; } .b { color: #0d22aa; font-weight: bold; }
.z { color: #808080; } a { color: #0645ad; } a:visited { color: #0b0080; }
"""


def _wants_html(request: Request) -> bool:
    accept = request.headers.get("accept", "").lower()
    return request.method in ("GET", "HEAD") and "text/html" in accept


def _render(value, depth: int = 0) -> str:
    pad, inner = _INDENT * depth, _INDENT * (depth + 1)
    if isinstance(value, dict):
        if not value:
            return "{}"
        rows = [f'{inner}<span class="k">{html.escape(json.dumps(k))}</span>: {_render(v, depth + 1)}'
                for k, v in value.items()]
        return "{\n" + ",\n".join(rows) + f"\n{pad}}}"
    if isinstance(value, list):
        if not value:
            return "[]"
        return "[\n" + ",\n".join(inner + _render(v, depth + 1) for v in value) + f"\n{pad}]"
    if isinstance(value, str):
        text = html.escape(json.dumps(value))
        if value.startswith(("http://", "https://")):
            return f'"<a href="{html.escape(value, quote=True)}">{html.escape(value)}</a>"'
        return f'<span class="s">{text}</span>'
    if isinstance(value, bool):
        return f'<span class="b">{"true" if value else "false"}</span>'
    if value is None:
        return '<span class="z">null</span>'
    return f'<span class="n">{html.escape(json.dumps(value))}</span>'


def render_page(data, title: str) -> str:
    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head>"
            f"<body><pre>{_render(data)}</pre></body></html>")


def install_html_view(app: FastAPI) -> None:
    @app.middleware("http")
    async def _html_view(request: Request, call_next):
        response = await call_next(request)
        if (not request.url.path.startswith("/piwebapi") or not _wants_html(request)
                or not response.headers.get("content-type", "").startswith("application/json")):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        try:
            data = json.loads(body) if body else None
            page, ctype = render_page(data, str(request.url)).encode(), b"text/html; charset=utf-8"
        except json.JSONDecodeError:
            page, ctype = body, response.headers["content-type"].encode()
        out = Response(page, status_code=response.status_code)
        # Keep every original header (several WWW-Authenticate challenges included).
        out.raw_headers = [h for h in response.raw_headers if h[0].lower() not in (b"content-length", b"content-type")] + [
            (b"content-type", ctype), (b"content-length", str(len(page)).encode())]
        return out
