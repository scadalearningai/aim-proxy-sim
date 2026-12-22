"""/streams/{webId}/...: read and write time-series data for points and attributes."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .. import data
from ..auth import require_principal
from ..db import Obj
from ..errors import PIError
from ..lookup import get_store, read_json, resolve
from ..pitime import parse_interval, parse_time

router = APIRouter(prefix="/piwebapi/streams", tags=["Stream"], dependencies=[Depends(require_principal)])


def stream_target(request: Request, webid: str) -> tuple[Obj | None, Obj | None]:
    """Return (point, attribute) for a stream WebId. Attribute support is added by the AF module."""
    obj = resolve(request, webid, "point", "attribute")
    if obj.kind == "point":
        return obj, None
    from .af import attribute_point
    return attribute_point(request, obj), obj


def ptime(expr: str, name: str) -> datetime:
    try:
        return parse_time(expr)
    except ValueError as e:
        raise PIError(400, f"{name}: {e}") from None


def units_of(point: Obj | None, attr: Obj | None) -> str:
    if attr is not None and attr.props.get("units"):
        return attr.props["units"]
    return point.props.get("units", "") if point else ""


def write_result(errors: list[str | None]) -> Response:
    if all(e is None for e in errors):
        return Response(status_code=202)
    if all(e is not None for e in errors):
        return JSONResponse({"Errors": [e for e in errors if e]}, status_code=400)
    return JSONResponse({"Items": [{"Status": 202, "Content": None} if e is None
                                   else {"Status": 400, "Content": {"Errors": [e]}} for e in errors]},
                        status_code=207)


def do_write(request: Request, webid: str, items: list, update_option: str) -> list[str | None]:
    point, attr = stream_target(request, webid)
    if attr is not None:
        from .af import write_attribute_values
        return write_attribute_values(request, attr, point, items, update_option)
    try:
        return data.write_values(get_store(request), point, items, update_option)
    except ValueError as e:
        raise PIError(400, str(e)) from None


def read_values(request: Request, webid: str, fn, *args) -> tuple[list[data.TimedValue], str]:
    point, attr = stream_target(request, webid)
    if point is None:
        from .af import static_values
        return static_values(attr), units_of(None, attr)
    try:
        return fn(get_store(request), point, *args), units_of(point, attr)
    except ValueError as e:
        raise PIError(400, str(e)) from None


def values_json(vals: list[data.TimedValue], units: str) -> dict:
    return {"Links": {}, "Items": [v.to_json(units) for v in vals], "UnitsAbbreviation": units}


@router.get("/{webId}/value")
def get_value(webId: str, request: Request, time: str | None = None):
    if time:
        when = ptime(time, "time")
        vals, units = read_values(request, webId, lambda s, p: [data.value_at(s, p, when)])
    else:
        vals, units = read_values(request, webId, lambda s, p: [data.current_value(s, p)])
    return vals[0].to_json(units)


@router.get("/{webId}/end")
def get_end(webId: str, request: Request):
    vals, units = read_values(request, webId, lambda s, p: [data.end_value(s, p)])
    return vals[0].to_json(units)


@router.get("/{webId}/recorded")
def get_recorded(webId: str, request: Request, startTime: str = "*-1d", endTime: str = "*",
                 maxCount: int = Query(1000, ge=1, le=150000)):
    start, end = ptime(startTime, "startTime"), ptime(endTime, "endTime")
    return values_json(*read_values(request, webId, data.recorded, start, end, maxCount))


@router.get("/{webId}/interpolated")
def get_interpolated(webId: str, request: Request, startTime: str = "*-1d", endTime: str = "*",
                     interval: str = "1h"):
    start, end = ptime(startTime, "startTime"), ptime(endTime, "endTime")
    try:
        step = parse_interval(interval)
    except ValueError as e:
        raise PIError(400, f"interval: {e}") from None
    if abs((end - start) / step) > 150000:
        raise PIError(400, "The requested interpolation would return more than 150000 values.")
    return values_json(*read_values(request, webId, data.interpolated, start, end, step))


@router.get("/{webId}/plot")
def get_plot(webId: str, request: Request, startTime: str = "*-1d", endTime: str = "*",
             intervals: int = Query(24, ge=1, le=10000)):
    start, end = ptime(startTime, "startTime"), ptime(endTime, "endTime")
    return values_json(*read_values(request, webId, data.plot, start, end, intervals))


@router.get("/{webId}/summary")
def get_summary(webId: str, request: Request, startTime: str = "*-1d", endTime: str = "*",
                summaryType: list[str] = Query(default=["Total"])):
    start, end = ptime(startTime, "startTime"), ptime(endTime, "endTime")
    types = [t.strip() for v in summaryType for t in v.split(",") if t.strip()] or ["Total"]
    point, attr = stream_target(request, webId)
    try:
        if point is None:
            rows = data.static_summary(attr.props.get("value"), start, end, types)
        else:
            rows = data.summary(get_store(request), point, start, end, types)
    except ValueError as e:
        raise PIError(400, str(e)) from None
    units = units_of(point, attr)
    return {"Links": {}, "Items": [{"Type": r["Type"], "Value": r["Value"].to_json(units)} for r in rows]}


@router.post("/{webId}/value")
async def post_value(webId: str, request: Request, updateOption: str = "Replace", bufferOption: str = "BufferIfPossible"):
    body = await read_json(request)
    return write_result(await run_in_threadpool(do_write, request, webId, [body], updateOption))


@router.post("/{webId}/recorded")
async def post_recorded(webId: str, request: Request, updateOption: str = "Replace",
                        bufferOption: str = "BufferIfPossible"):
    body = await read_json(request, list)
    if not body:
        raise PIError(400, "At least one value is required.")
    return write_result(await run_in_threadpool(do_write, request, webId, body, updateOption))


@router.delete("/{webId}/recorded", status_code=204)
def delete_recorded(webId: str, request: Request, startTime: str | None = None, endTime: str | None = None):
    """Simulator extension: remove client-written values in a range."""
    if not startTime or not endTime:
        raise PIError(400, "startTime and endTime are required.")
    start, end = ptime(startTime, "startTime"), ptime(endTime, "endTime")
    point, attr = stream_target(request, webId)
    if point is None:
        raise PIError(400, "Static attributes have no recorded values to delete.")
    lo, hi = sorted((start, end))
    get_store(request).delete_values(point.id, lo, hi)
    return Response(status_code=204)
