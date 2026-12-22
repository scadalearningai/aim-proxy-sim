"""Resolve WebIds / paths to stored objects, with PI-style errors."""
from __future__ import annotations

import json

from fastapi import Request

from .db import Obj, Store
from .errors import PIError
from .webid import parse_webid

KIND_LABEL = {"dataserver": "data server", "point": "PI Point", "assetserver": "asset server",
              "assetdatabase": "asset database", "element": "element", "attribute": "attribute"}


# Characters PI / AF reserve for paths, wildcards and ConfigString syntax.
INVALID_NAME_CHARS = {
    "point": set("\\*?;{}[]|'\"`"),
    "element": set("\\|*?;{}[]"),
    "attribute": set("\\|*?;{}[]"),
}


def check_name(kind: str, name) -> str:
    """A stripped, valid object name; 400 if empty or containing reserved characters."""
    if not isinstance(name, str) or not name.strip():
        raise PIError(400, "Name is required.")
    bad = sorted(set(name) & INVALID_NAME_CHARS.get(kind, set()))
    if bad:
        raise PIError(400, f"The name '{name}' contains invalid characters: {' '.join(bad)}")
    return name.strip()


def get_store(request: Request) -> Store:
    return request.app.state.store


def resolve(request: Request, webid: str, *kinds: str) -> Obj:
    try:
        info = parse_webid(webid)
    except ValueError as e:
        raise PIError(400, str(e)) from None
    if kinds and info.kind not in kinds:
        raise PIError(400, f"The WebID '{webid}' does not identify a {' or '.join(KIND_LABEL[k] for k in kinds)}.")
    store = get_store(request)
    obj = store.get(info.uid) if info.uid else store.get_by_path(info.path)
    if obj is None or obj.kind != info.kind:
        raise PIError(404, "The specified object was not found.")
    return obj


def resolve_path(request: Request, path: str, kind: str) -> Obj:
    obj = get_store(request).get_by_path(path or "")
    if obj is None or obj.kind != kind:
        raise PIError(404, f"The specified {KIND_LABEL[kind]} '{path}' was not found.")
    return obj


def multiple(request: Request, kind: str, paths: list[str], webids: list[str]) -> dict:
    from .serializers import to_json
    if not paths and not webids:
        raise PIError(400, "At least one 'path' or 'webId' query parameter is required.")
    items = []
    for ident, typ in [(p, "Path") for p in paths] + [(w, "WebID") for w in webids]:
        try:
            obj = resolve_path(request, ident, kind) if typ == "Path" else resolve(request, ident, kind)
            items.append({"Identifier": ident, "IdentifierType": typ, "Object": to_json(request, obj),
                          "Exception": None})
        except PIError as e:
            items.append({"Identifier": ident, "IdentifierType": typ, "Object": None,
                          "Exception": {"Errors": e.messages}})
    return {"Links": {}, "Items": items}


async def read_json(request: Request, expect: type = dict):
    try:
        body = json.loads(await request.body() or b"null")
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise PIError(400, "The request body is not valid JSON.") from None
    if not isinstance(body, expect):
        raise PIError(400, f"The request body must be a JSON {'object' if expect is dict else 'array'}.")
    return body
