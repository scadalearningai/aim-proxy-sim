"""Load the initial PI Data Archive points and AF hierarchy from seed.yaml."""
from __future__ import annotations

from pathlib import Path

import yaml

from .attrtypes import coerce_static
from .config import Settings
from .db import Obj, Store


def next_point_id(store: Store, dataserver: Obj) -> int:
    ids = [p.props.get("point_id", 0) for p in store.children(dataserver.id, "point", max_count=10**9)]
    return max(ids, default=0) + 1


def point_props(spec: dict, point_id: int) -> dict:
    props = {
        "point_id": point_id,
        "point_type": spec.get("type", "Float32"),
        "units": spec.get("units", ""),
        "descriptor": spec.get("descriptor", ""),
        "interval_s": spec.get("interval", 60),
        "generator": spec.get("generator", {"type": "sine", "amplitude": 50, "offset": 50, "period": 3600}),
    }
    if props["point_type"] == "Digital":
        props["digital_states"] = spec.get("states") or props["generator"].get("states") or ["Off", "On"]
    return props


def _attr_props(spec: dict) -> dict:
    attr_type = spec.get("type", "Double")
    value = spec.get("value")
    if value is not None and not spec.get("data_reference"):
        try:
            value = coerce_static(attr_type, value)
        except ValueError as e:
            raise ValueError(f"seed attribute '{spec.get('name')}': {e}") from None
    return {
        "type": attr_type,
        "units": spec.get("units", ""),
        "data_reference": spec.get("data_reference", ""),
        "config_string": spec.get("config_string", ""),
        "value": value,
    }


def _load_attributes(store: Store, parent: Obj, specs: list[dict]) -> None:
    for a in specs or []:
        obj = store.create("attribute", a["name"], parent.id, _attr_props(a), a.get("description", ""))
        _load_attributes(store, obj, a.get("attributes", []))


def _load_elements(store: Store, parent: Obj, specs: list[dict]) -> None:
    for e in specs or []:
        obj = store.create("element", e["name"], parent.id, {}, e.get("description", ""))
        _load_attributes(store, obj, e.get("attributes", []))
        _load_elements(store, obj, e.get("elements", []))


def load_seed(store: Store, seed_path: str | Path, settings: Settings) -> None:
    """Populate an empty store. A missing seed file still creates the two servers."""
    if not store.is_empty():
        return
    data = {}
    if seed_path and Path(seed_path).is_file():
        data = yaml.safe_load(Path(seed_path).read_text(encoding="utf-8")) or {}
    with store.transaction():  # one commit, and nothing half-loaded if the seed is broken
        ds = store.create("dataserver", settings.server_name, None, {})
        for i, p in enumerate(data.get("points", []), start=1):
            store.create("point", p["name"], ds.id, point_props(p, i), p.get("descriptor", ""))
        af = store.create("assetserver", settings.af_server_name, None, {})
        for db in data.get("databases", []):
            dbo = store.create("assetdatabase", db["name"], af.id, {}, db.get("description", ""))
            _load_elements(store, dbo, db.get("elements", []))
