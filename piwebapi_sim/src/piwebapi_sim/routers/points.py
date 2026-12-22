"""PI Data Archive: /dataservers and /points."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response

from ..auth import require_principal
from ..generators import generate
from ..errors import PIError
from ..links import api_url
from ..data import CEIL, FLOOR
from ..lookup import check_name, get_store, multiple, read_json, resolve, resolve_path
from ..seed import next_point_id, point_props
from ..serializers import items, to_json, webid_for

router = APIRouter(prefix="/piwebapi", tags=["Data Archive"], dependencies=[Depends(require_principal)])

POINT_TYPES = ["Float16", "Float32", "Float64", "Int16", "Int32", "Digital", "String"]


def _point_type(value) -> str:
    match = next((t for t in POINT_TYPES if isinstance(value, str) and t.lower() == value.lower()), None)
    if match is None:
        raise PIError(400, f"Invalid PointType '{value}'. Valid values: {', '.join(POINT_TYPES)}.")
    return match


@router.get("/dataservers")
def list_dataservers(request: Request, path: str | None = None):
    if path is not None:
        return to_json(request, resolve_path(request, path, "dataserver"))
    return items(request, get_store(request).all_of_kind("dataserver"), api_url(request, "dataservers"))


@router.get("/dataservers/{webId}")
def get_dataserver(webId: str, request: Request):
    return to_json(request, resolve(request, webId, "dataserver"))


@router.get("/dataservers/{webId}/points")
def list_points(webId: str, request: Request, nameFilter: str = "*", startIndex: int = 0, maxCount: int = 1000):
    ds = resolve(request, webId, "dataserver")
    pts = get_store(request).children(ds.id, "point", nameFilter, startIndex, maxCount)
    return items(request, pts, api_url(request, "dataservers", webid_for(request, ds), "points"))


def _validated_extensions(body: dict, ptype: str) -> tuple[float, list[str], dict | None]:
    """Validate simulator-only fields: Interval, DigitalStates, Generator."""
    interval = body.get("Interval", 60)
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not 0 < interval <= 86400 * 366:
        raise PIError(400, "Interval must be a number of seconds greater than 0.")
    states = body.get("DigitalStates", ["Off", "On"])
    if (not isinstance(states, list) or not states
            or not all(isinstance(x, str) and x.strip() for x in states)):
        raise PIError(400, "DigitalStates must be a non-empty list of state names.")
    gen = body.get("Generator")
    if gen is not None:
        if not isinstance(gen, dict):
            raise PIError(400, "Generator must be an object such as {\"type\": \"sine\", \"period\": 3600}.")
        try:
            from datetime import datetime, timezone
            generate(gen, datetime.now(timezone.utc), "probe")
        except Exception as e:  # noqa: BLE001 - any bad generator config is a client error
            raise PIError(400, f"Invalid Generator: {e}") from None
    return float(interval), states, gen


def _default_generator(ptype: str, states: list[str]) -> dict:
    if ptype == "Digital":
        return {"type": "digital", "states": states, "period": 1800}
    if ptype == "String":
        return {"type": "step", "values": ["A", "B", "C"], "period": 3600}
    return {"type": "sine", "amplitude": 50, "offset": 50, "period": 3600}


@router.post("/dataservers/{webId}/points", status_code=201)
async def create_point(webId: str, request: Request):
    ds = resolve(request, webId, "dataserver")
    body = await read_json(request)
    name = check_name("point", body.get("Name"))
    ptype = _point_type(body.get("PointType", "Float32"))
    pclass = body.get("PointClass", "classic")
    if not isinstance(pclass, str) or pclass.lower() != "classic":
        raise PIError(400, "Only the 'classic' PointClass is supported by the simulator.")
    interval, states, gen = _validated_extensions(body, ptype)
    store = get_store(request)
    spec = {"type": ptype, "units": str(body.get("EngineeringUnits") or ""),
            "descriptor": str(body.get("Descriptor") or ""), "interval": interval, "states": states,
            "generator": gen or _default_generator(ptype, states)}
    try:
        p = store.create("point", name, ds.id, point_props(spec, next_point_id(store, ds)))
    except ValueError as e:
        raise PIError(409, str(e)) from None
    return Response(status_code=201, headers={"Location": api_url(request, "points", webid_for(request, p))})


@router.get("/points")
def get_point_by_path(request: Request, path: str = Query(...)):
    return to_json(request, resolve_path(request, path, "point"))


@router.get("/points/multiple")
def get_points_multiple(request: Request, path: list[str] = Query(default=[]), webId: list[str] = Query(default=[])):
    return multiple(request, "point", path, webId)


@router.get("/points/{webId}")
def get_point(webId: str, request: Request):
    return to_json(request, resolve(request, webId, "point"))


@router.get("/points/{webId}/attributes")
def get_point_attributes(webId: str, request: Request, name: list[str] = Query(default=[])):
    """Classic PI point attributes (descriptor, engunits, pointtype, ...)."""
    p = resolve(request, webId, "point")
    attrs = {"tag": p.name, "descriptor": p.props.get("descriptor", ""), "engunits": p.props.get("units", ""),
             "pointtype": p.props.get("point_type", "Float32"), "pointid": p.props.get("point_id", 0),
             "ptclassname": "classic", "step": int(p.props.get("point_type") in ("Digital", "String", "Int16", "Int32")),
             "span": 100.0, "zero": 0.0, "future": 0, "scan": 1,
             "digitalset": f"{p.name}_states" if p.props.get("point_type") == "Digital" else ""}
    wanted = {n.lower() for n in name}
    return {"Links": {}, "Items": [{"Name": k, "Value": v} for k, v in attrs.items() if not wanted or k in wanted]}


@router.patch("/points/{webId}", status_code=204)
@router.put("/points/{webId}", status_code=204)
async def update_point(webId: str, request: Request):
    p = resolve(request, webId, "point")
    body = await read_json(request)
    props = {}
    if "Descriptor" in body:
        props["descriptor"] = str(body["Descriptor"] or "")
    if "EngineeringUnits" in body:
        props["units"] = str(body["EngineeringUnits"] or "")
    type_changed = False
    if "PointType" in body:
        props["point_type"] = _point_type(body["PointType"])
        type_changed = props["point_type"] != p.props.get("point_type", "Float32")
    if type_changed:
        # A new type gets a matching generator; archived values of the old type are discarded.
        _, states, gen = _validated_extensions(body, props["point_type"])
        props["generator"] = gen or _default_generator(props["point_type"], states)
        if props["point_type"] == "Digital":
            props["digital_states"] = states
    name = body.get("Name")
    if name is not None:
        name = check_name("point", name)
    store = get_store(request)
    try:
        store.update(p.id, name=name, props=props)
    except ValueError as e:
        raise PIError(409, str(e)) from None
    if type_changed:
        store.delete_values(p.id, FLOOR, CEIL)
    return Response(status_code=204)


@router.delete("/points/{webId}", status_code=204)
def delete_point(webId: str, request: Request):
    p = resolve(request, webId, "point")
    get_store(request).delete(p.id)
    return Response(status_code=204)
