"""Minimal PI AF: asset servers, databases, elements and attributes."""
from __future__ import annotations

import fnmatch
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from .. import data
from ..attrtypes import coerce_static  # noqa: F401 - re-exported for callers of routers.af
from ..auth import require_principal
from ..configstring import option, point_id_of, resolve_config_string
from ..db import Obj
from ..errors import PIError
from ..links import api_url
from ..lookup import check_name, get_store, multiple, read_json, resolve, resolve_path
from ..serializers import items, to_json, webid_for

router = APIRouter(prefix="/piwebapi", tags=["Asset Framework"], dependencies=[Depends(require_principal)])

PI_POINT = "PI Point"


# ---- helpers used by streams ------------------------------------------------
def find_attribute_point(request: Request, attr: Obj) -> tuple[Obj | None, str, dict]:
    """(point or None, resolved path, options) for a PI Point attribute. Raises ValueError if malformed."""
    if attr.props.get("data_reference") != PI_POINT:
        return None, "", {}
    store = get_store(request)
    try:
        path, opts = resolve_config_string(attr.props.get("config_string", ""), attr, store,
                                           request.app.state.settings)
    except ValueError:
        return None, "", {}
    obj = store.get_by_path(path)
    if obj is None or obj.kind != "point":
        obj = _point_by_id(store, path, point_id_of(attr.props.get("config_string", "")))
    return obj, path, opts


def _point_by_id(store, path: str, pid: int | None) -> Obj | None:
    """Fallback for a renamed tag: the point with this id on the referenced data server."""
    if pid is None:
        return None
    server = store.get_by_path("\\\\" + path.lstrip("\\").split("\\", 1)[0])
    if server is None or server.kind != "dataserver":
        return None
    return next((p for p in store.children(server.id, "point", max_count=10**9)
                 if p.props.get("point_id") == pid), None)


def attribute_point(request: Request, attr: Obj) -> Obj | None:
    """The PI Point behind an attribute, None for static attributes; 404 if the reference dangles."""
    if attr.props.get("data_reference") != PI_POINT:
        return None
    point, path, _ = find_attribute_point(request, attr)
    if point is None:
        raise PIError(404, f"PI Point not found '{path or attr.props.get('config_string', '')}'.")
    return point


def static_values(attr: Obj) -> list[data.TimedValue]:
    return [data.TimedValue(datetime.now(timezone.utc), attr.props.get("value"))]


def write_attribute_values(request: Request, attr: Obj, point: Obj | None, values: list,
                           update_option: str) -> list[str | None]:
    _, _, opts = find_attribute_point(request, attr)
    if (option(opts, "ReadOnly") or "").lower() == "true":
        raise PIError(400, f"Attribute '{attr.path}' is read-only.")
    if point is not None:
        try:
            return data.write_values(get_store(request), point, values, update_option)
        except ValueError as e:
            raise PIError(400, str(e)) from None
    errors: list[str | None] = []
    for v in values:
        try:
            if not isinstance(v, dict) or "Value" not in v:
                raise ValueError("Value is required.")
            new = coerce_static(attr.props.get("type", ""), v["Value"])
            get_store(request).update(attr.id, props={"value": new})
            errors.append(None)
        except ValueError as e:
            errors.append(str(e))
    return errors


# ---- asset servers / databases ---------------------------------------------
@router.get("/assetservers")
def list_assetservers(request: Request, path: str | None = None):
    if path is not None:
        return to_json(request, resolve_path(request, path, "assetserver"))
    return items(request, get_store(request).all_of_kind("assetserver"), api_url(request, "assetservers"))


@router.get("/assetservers/{webId}")
def get_assetserver(webId: str, request: Request):
    return to_json(request, resolve(request, webId, "assetserver"))


@router.get("/assetservers/{webId}/assetdatabases")
def list_databases(webId: str, request: Request):
    srv = resolve(request, webId, "assetserver")
    return items(request, get_store(request).children(srv.id, "assetdatabase", max_count=10**6),
                 api_url(request, "assetservers", webid_for(request, srv), "assetdatabases"))


@router.get("/assetdatabases")
def get_database_by_path(request: Request, path: str = Query(...)):
    return to_json(request, resolve_path(request, path, "assetdatabase"))


@router.get("/assetdatabases/{webId}")
def get_database(webId: str, request: Request):
    return to_json(request, resolve(request, webId, "assetdatabase"))


# ---- elements ---------------------------------------------------------------
def _children_elements(request: Request, parent: Obj, nameFilter: str, startIndex: int, maxCount: int, link: str):
    objs = get_store(request).children(parent.id, "element", nameFilter, startIndex, maxCount)
    return items(request, objs, link)


async def _create_child(request: Request, parent: Obj, kind: str, props: dict, body: dict) -> Response:
    name = check_name(kind, body.get("Name"))
    try:
        obj = get_store(request).create(kind, name, parent.id, props, str(body.get("Description") or ""))
    except ValueError as e:
        raise PIError(409, str(e)) from None
    route = "elements" if kind == "element" else "attributes"
    return Response(status_code=201, headers={"Location": api_url(request, route, webid_for(request, obj))})


@router.get("/assetdatabases/{webId}/elements")
def list_db_elements(webId: str, request: Request, nameFilter: str = "*", startIndex: int = 0, maxCount: int = 1000):
    db = resolve(request, webId, "assetdatabase")
    return _children_elements(request, db, nameFilter, startIndex, maxCount,
                              api_url(request, "assetdatabases", webid_for(request, db), "elements"))


@router.post("/assetdatabases/{webId}/elements", status_code=201)
async def create_db_element(webId: str, request: Request):
    db = resolve(request, webId, "assetdatabase")
    return await _create_child(request, db, "element", {}, await read_json(request))


@router.get("/elements")
def get_element_by_path(request: Request, path: str = Query(...)):
    return to_json(request, resolve_path(request, path, "element"))


@router.get("/elements/multiple")
def get_elements_multiple(request: Request, path: list[str] = Query(default=[]), webId: list[str] = Query(default=[])):
    return multiple(request, "element", path, webId)


@router.get("/elements/{webId}")
def get_element(webId: str, request: Request):
    return to_json(request, resolve(request, webId, "element"))


@router.get("/elements/{webId}/elements")
def list_child_elements(webId: str, request: Request, nameFilter: str = "*", startIndex: int = 0,
                        maxCount: int = 1000):
    el = resolve(request, webId, "element")
    return _children_elements(request, el, nameFilter, startIndex, maxCount,
                              api_url(request, "elements", webid_for(request, el), "elements"))


@router.post("/elements/{webId}/elements", status_code=201)
async def create_child_element(webId: str, request: Request):
    el = resolve(request, webId, "element")
    return await _create_child(request, el, "element", {}, await read_json(request))


def _patch(request: Request, obj: Obj, props: dict, body: dict) -> Response:
    name = body.get("Name")
    if name is not None:
        name = check_name(obj.kind, name)
    desc = body.get("Description")
    try:
        get_store(request).update(obj.id, name=name,
                                  description=str(desc) if desc is not None else None, props=props)
    except ValueError as e:
        raise PIError(409, str(e)) from None
    return Response(status_code=204)


@router.patch("/elements/{webId}", status_code=204)
async def patch_element(webId: str, request: Request):
    el = resolve(request, webId, "element")
    return _patch(request, el, {}, await read_json(request))


@router.delete("/elements/{webId}", status_code=204)
def delete_element(webId: str, request: Request):
    get_store(request).delete(resolve(request, webId, "element").id)
    return Response(status_code=204)


def _attribute_tree(request: Request, parent: Obj, nameFilter: str) -> list[Obj]:
    store = get_store(request)
    out = []
    for a in store.children(parent.id, "attribute", max_count=10**6):
        out.append(a)
        out.extend(_attribute_tree(request, a, "*"))
    return [a for a in out if fnmatch.fnmatchcase(a.name.upper(), (nameFilter or "*").upper())]


@router.get("/elements/{webId}/attributes")
def list_element_attributes(webId: str, request: Request, nameFilter: str = "*", searchFullHierarchy: bool = False,
                            startIndex: int = 0, maxCount: int = 1000):
    el = resolve(request, webId, "element")
    if searchFullHierarchy:
        objs = _attribute_tree(request, el, nameFilter)[startIndex:startIndex + maxCount]
    else:
        objs = get_store(request).children(el.id, "attribute", nameFilter, startIndex, maxCount)
    return items(request, objs, api_url(request, "elements", webid_for(request, el), "attributes"))


# ---- attributes -------------------------------------------------------------
async def _attribute_props(request: Request, parent: Obj, body: dict) -> dict:
    for key in ("Type", "DataReferencePlugIn", "ConfigString", "DefaultUnitsName"):
        if body.get(key) is not None and not isinstance(body[key], str):
            raise PIError(400, f"{key} must be a string.")
    dr = body.get("DataReferencePlugIn") or ""
    if dr not in ("", PI_POINT):
        raise PIError(400, f"DataReferencePlugIn '{dr}' is not supported (use 'PI Point' or none).")
    props = {"type": body.get("Type", "Double"), "units": body.get("DefaultUnitsName", ""),
             "data_reference": dr, "config_string": body.get("ConfigString", "") if dr else "", "value": None}
    if dr:
        probe = Obj(uuid4(), "attribute", parent.id, str(body.get("Name", "")), parent.path + "|probe")
        try:
            resolve_config_string(props["config_string"], probe, get_store(request), request.app.state.settings)
        except ValueError as e:
            raise PIError(400, str(e)) from None
    elif "Value" in body:
        try:
            props["value"] = coerce_static(props["type"], body["Value"])
        except ValueError as e:
            raise PIError(400, str(e)) from None
    return props


@router.post("/elements/{webId}/attributes", status_code=201)
async def create_element_attribute(webId: str, request: Request):
    el = resolve(request, webId, "element")
    body = await read_json(request)
    return await _create_child(request, el, "attribute", await _attribute_props(request, el, body), body)


@router.get("/attributes")
def get_attribute_by_path(request: Request, path: str = Query(...)):
    return to_json(request, resolve_path(request, path, "attribute"))


@router.get("/attributes/multiple")
def get_attributes_multiple(request: Request, path: list[str] = Query(default=[]), webId: list[str] = Query(default=[])):
    return multiple(request, "attribute", path, webId)


@router.get("/attributes/{webId}")
def get_attribute(webId: str, request: Request):
    return to_json(request, resolve(request, webId, "attribute"))


@router.get("/attributes/{webId}/attributes")
def list_child_attributes(webId: str, request: Request, nameFilter: str = "*", startIndex: int = 0,
                          maxCount: int = 1000):
    a = resolve(request, webId, "attribute")
    return items(request, get_store(request).children(a.id, "attribute", nameFilter, startIndex, maxCount),
                 api_url(request, "attributes", webid_for(request, a), "attributes"))


@router.post("/attributes/{webId}/attributes", status_code=201)
async def create_child_attribute(webId: str, request: Request):
    a = resolve(request, webId, "attribute")
    body = await read_json(request)
    return await _create_child(request, a, "attribute", await _attribute_props(request, a, body), body)


@router.patch("/attributes/{webId}", status_code=204)
async def patch_attribute(webId: str, request: Request):
    a = resolve(request, webId, "attribute")
    body = await read_json(request)
    props = {}
    if "DefaultUnitsName" in body:
        props["units"] = str(body["DefaultUnitsName"] or "")
    if "Type" in body:
        props["type"] = str(body["Type"])
    if "DataReferencePlugIn" in body or "ConfigString" in body:
        merged = {"DataReferencePlugIn": body.get("DataReferencePlugIn", a.props.get("data_reference", "")),
                  "ConfigString": body.get("ConfigString", a.props.get("config_string", "")),
                  "Type": props.get("type", a.props.get("type")), "Name": a.name}
        new = await _attribute_props(request, get_store(request).get(a.parent_id), merged)
        props.update(data_reference=new["data_reference"], config_string=new["config_string"])
    return _patch(request, a, props, body)


@router.delete("/attributes/{webId}", status_code=204)
def delete_attribute(webId: str, request: Request):
    get_store(request).delete(resolve(request, webId, "attribute").id)
    return Response(status_code=204)


@router.get("/attributes/{webId}/value")
def get_attribute_value(webId: str, request: Request):
    from .streams import get_value
    resolve(request, webId, "attribute")
    return get_value(webId, request)


@router.put("/attributes/{webId}/value", status_code=204)
async def put_attribute_value(webId: str, request: Request):
    a = resolve(request, webId, "attribute")
    body = await read_json(request)
    point = attribute_point(request, a)
    errors = await run_in_threadpool(write_attribute_values, request, a, point, [body], "Replace")
    if errors[0]:
        raise PIError(400, errors[0])
    return Response(status_code=204)
