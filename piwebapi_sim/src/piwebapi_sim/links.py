"""Absolute URL helpers for the Links blocks."""
from __future__ import annotations

from urllib.parse import quote, urlencode

from fastapi import Request


def api_url(request: Request, *parts: str, **query) -> str:
    base = str(request.base_url).rstrip("/") + "/piwebapi"
    path = "/".join(quote(p, safe="") for p in parts if p)
    url = f"{base}/{path}" if path else base
    q = {k: v for k, v in query.items() if v is not None}
    return f"{url}?{urlencode(q, doseq=True)}" if q else url
