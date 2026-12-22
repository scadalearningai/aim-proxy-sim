"""PI Point data reference ConfigString resolution.

Supports options after ';' (key=value), a '?<pointid>' suffix, a missing server prefix
(the default data server is used) and AF substitution parameters:
%Server%, %Element%, %..\\Element%, %Attribute%, %..|Attribute%, %Database%.
"""
from __future__ import annotations

import re

from .config import Settings
from .db import Obj, Store

_TOKEN = re.compile(r"%([^%]*)%")


def _ancestor(store: Store, obj: Obj, kind: str) -> Obj | None:
    cur = store.get(obj.parent_id)
    while cur is not None and cur.kind != kind:
        cur = store.get(cur.parent_id)
    return cur


def parse_options(config: str) -> tuple[str, dict[str, str]]:
    ref, _, rest = config.partition(";")
    options: dict[str, str] = {}
    for part in rest.split(";"):
        if part.strip():
            key, _, value = part.partition("=")
            options[key.strip()] = value.strip()
    return ref.strip(), options


def option(options: dict[str, str], key: str) -> str | None:
    return next((v for k, v in options.items() if k.lower() == key.lower()), None)


def point_id_of(config: str) -> int | None:
    """The numeric point id from a '\\\\server\\tag?<pointid>' (or '?<guid>?<pointid>') reference."""
    ref, _ = parse_options(config or "")
    for part in reversed(ref.split("?")[1:]):
        if part.strip().isdigit():
            return int(part.strip())
    return None


def resolve_config_string(config: str, attr: Obj, store: Store, settings: Settings) -> tuple[str, dict[str, str]]:
    """Return (PI Point path, options). Raises ValueError for an unusable ConfigString."""
    ref, options = parse_options(config or "")
    if "?" in ref:
        ref = ref.split("?", 1)[0]
    if not ref:
        raise ValueError("ConfigString is empty.")

    element = _ancestor(store, attr, "element")
    parent = store.get(attr.parent_id)

    def sub(m: re.Match) -> str:
        token = m.group(1).lower()
        if token == "server":
            return settings.server_name
        if token == "attribute":
            return attr.name
        if token == "element" and element is not None:
            return element.name
        if token == "..\\element" and element is not None:
            up = store.get(element.parent_id)
            if up is not None and up.kind == "element":
                return up.name
        if token == "..|attribute" and parent is not None and parent.kind == "attribute":
            return parent.name
        if token == "database":
            db = _ancestor(store, attr, "assetdatabase")
            if db is not None:
                return db.name
        raise ValueError(f"Cannot resolve substitution parameter '%{m.group(1)}%' in ConfigString '{config}'.")

    path = _TOKEN.sub(sub, ref)
    if not path.startswith("\\\\"):
        path = f"\\\\{settings.server_name}\\{path.lstrip(chr(92))}"
    return path, options
