"""JSON shapes matching PI Web API responses."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Request

from .db import Obj
from .links import api_url
from .pitime import format_time
from .webid import make_path_webid

DATA_SERVER_VERSION = "3.4.445.688"
AF_SERVER_VERSION = "2.10.9.593"
STEP_TYPES = {"Digital", "String", "Int16", "Int32"}


def webid_for(request: Request, obj: Obj) -> str:
    wanted = next((v for k, v in request.query_params.multi_items() if k.lower() == "webidtype"), "")
    if wanted.lower() == "pathonly":
        return make_path_webid(obj.kind, obj.path)
    return obj.webid


def _parent_webid(request: Request, obj: Obj) -> str | None:
    parent = request.app.state.store.get(obj.parent_id)
    return webid_for(request, parent) if parent else None


def point_json(request: Request, p: Obj) -> dict:
    w = webid_for(request, p)
    ptype = p.props.get("point_type", "Float32")
    return {
        "WebId": w,
        "Id": p.props.get("point_id", 0),
        "Name": p.name,
        "Path": p.path,
        "Descriptor": p.props.get("descriptor", ""),
        "PointClass": "classic",
        "PointType": ptype,
        "DigitalSetName": f"{p.name}_states" if ptype == "Digital" else "",
        "EngineeringUnits": p.props.get("units", ""),
        "Span": 100.0,
        "Zero": 0.0,
        "Step": ptype in STEP_TYPES,
        "Future": False,
        "DisplayDigits": -5,
        "Links": {
            "Self": api_url(request, "points", w),
            "DataServer": api_url(request, "dataservers", _parent_webid(request, p) or ""),
            "Attributes": api_url(request, "points", w, "attributes"),
            "InterpolatedData": api_url(request, "streams", w, "interpolated"),
            "RecordedData": api_url(request, "streams", w, "recorded"),
            "PlotData": api_url(request, "streams", w, "plot"),
            "SummaryData": api_url(request, "streams", w, "summary"),
            "Value": api_url(request, "streams", w, "value"),
            "EndValue": api_url(request, "streams", w, "end"),
        },
    }


def dataserver_json(request: Request, d: Obj) -> dict:
    w = webid_for(request, d)
    return {
        "WebId": w,
        "Id": str(d.id),
        "Name": d.name,
        "Path": d.path,
        "IsConnected": True,
        "ServerVersion": DATA_SERVER_VERSION,
        "ServerTime": format_time(datetime.now(timezone.utc)),
        "Links": {
            "Self": api_url(request, "dataservers", w),
            "Points": api_url(request, "dataservers", w, "points"),
        },
    }


def assetserver_json(request: Request, a: Obj) -> dict:
    w = webid_for(request, a)
    return {
        "WebId": w, "Id": str(a.id), "Name": a.name, "Description": a.description, "Path": a.path,
        "IsConnected": True, "ServerVersion": AF_SERVER_VERSION,
        "Links": {"Self": api_url(request, "assetservers", w),
                  "Databases": api_url(request, "assetservers", w, "assetdatabases")},
    }


def assetdatabase_json(request: Request, d: Obj) -> dict:
    w = webid_for(request, d)
    return {
        "WebId": w, "Id": str(d.id), "Name": d.name, "Description": d.description, "Path": d.path,
        "Links": {"Self": api_url(request, "assetdatabases", w),
                  "Elements": api_url(request, "assetdatabases", w, "elements"),
                  "AssetServer": api_url(request, "assetservers", _parent_webid(request, d) or "")},
    }


def _ancestor(request: Request, obj: Obj, kind: str) -> Obj | None:
    store = request.app.state.store
    cur = store.get(obj.parent_id)
    while cur is not None and cur.kind != kind:
        cur = store.get(cur.parent_id)
    return cur


def element_json(request: Request, e: Obj) -> dict:
    store = request.app.state.store
    w = webid_for(request, e)
    parent = store.get(e.parent_id)
    db = _ancestor(request, e, "assetdatabase")
    links = {"Self": api_url(request, "elements", w),
             "Elements": api_url(request, "elements", w, "elements"),
             "Attributes": api_url(request, "elements", w, "attributes"),
             "Database": api_url(request, "assetdatabases", webid_for(request, db)) if db else ""}
    if parent is not None and parent.kind == "element":
        links["Parent"] = api_url(request, "elements", webid_for(request, parent))
    return {
        "WebId": w, "Id": str(e.id), "Name": e.name, "Description": e.description, "Path": e.path,
        "TemplateName": "", "HasChildren": bool(store.children(e.id, "element", max_count=1)),
        "CategoryNames": [], "Links": links,
    }


def attribute_json(request: Request, a: Obj) -> dict:
    from .routers.af import find_attribute_point
    store = request.app.state.store
    w = webid_for(request, a)
    parent = store.get(a.parent_id)
    element = _ancestor(request, a, "element")
    links = {"Self": api_url(request, "attributes", w),
             "Element": api_url(request, "elements", webid_for(request, element)) if element else "",
             "Attributes": api_url(request, "attributes", w, "attributes"),
             "Value": api_url(request, "attributes", w, "value"),
             "InterpolatedData": api_url(request, "streams", w, "interpolated"),
             "RecordedData": api_url(request, "streams", w, "recorded"),
             "PlotData": api_url(request, "streams", w, "plot"),
             "SummaryData": api_url(request, "streams", w, "summary"),
             "EndValue": api_url(request, "streams", w, "end")}
    if parent is not None and parent.kind == "attribute":
        links["Parent"] = api_url(request, "attributes", webid_for(request, parent))
    dr = a.props.get("data_reference", "")
    if dr:
        point, _, _ = find_attribute_point(request, a)
        if point is not None:
            links["Point"] = api_url(request, "points", webid_for(request, point))
    return {
        "WebId": w, "Id": str(a.id), "Name": a.name, "Description": a.description, "Path": a.path,
        "Type": a.props.get("type", "Double"), "TypeQualifier": "",
        "DefaultUnitsName": a.props.get("units", ""), "DataReferencePlugIn": dr,
        "ConfigString": a.props.get("config_string", "") if dr else "",
        "IsConfigurationItem": not dr,
        "HasChildren": bool(store.children(a.id, "attribute", max_count=1)),
        "Links": links,
    }


_BY_KIND = {"point": point_json, "dataserver": dataserver_json, "assetserver": assetserver_json,
            "assetdatabase": assetdatabase_json, "element": element_json, "attribute": attribute_json}


def to_json(request: Request, obj: Obj) -> dict:
    return _BY_KIND[obj.kind](request, obj)


def items(request: Request, objs: list[Obj], self_link: str) -> dict:
    return {"Links": {"Self": self_link} if self_link else {}, "Items": [to_json(request, o) for o in objs]}


def _field_tree(selected: str) -> dict:
    tree: dict = {}
    for spec in selected.split(";"):
        node = tree
        for part in [p.strip() for p in spec.split(".") if p.strip()]:
            node = node.setdefault(part.lower(), {})
    return tree


def _apply(data, tree: dict):
    if not tree:
        return data
    if isinstance(data, list):
        return [_apply(x, tree) for x in data]
    if not isinstance(data, dict):
        return data
    out = {}
    for k, v in data.items():
        sub = tree.get(k.lower())
        if sub is not None:
            out[k] = _apply(v, sub)
    return out


def select_fields(data, selected: str | None):
    """Apply PI Web API `selectedFields` ("Items.Name;Items.WebId"), case-insensitive."""
    if not selected or not selected.strip():
        return data
    return _apply(data, _field_tree(selected))
