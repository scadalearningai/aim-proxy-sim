"""/streamsets: the same stream calls for several WebIds at once."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .. import data
from ..auth import require_principal
from ..errors import PIError
from ..lookup import read_json
from ..pitime import parse_interval
from .streams import do_write, ptime, read_values, stream_target

router = APIRouter(prefix="/piwebapi/streamsets", tags=["StreamSet"], dependencies=[Depends(require_principal)])


def _need(webId: list[str]) -> list[str]:
    if not webId:
        raise PIError(400, "At least one 'webId' query parameter is required.")
    return webId


def _each(request: Request, webids: list[str], fn, *args, single: bool):
    out = []
    for w in _need(webids):
        try:
            point, attr = stream_target(request, w)
            obj = attr or point
            vals, units = read_values(request, w, fn, *args)
            item = {"WebId": w, "Name": obj.name, "Path": obj.path, "Links": {}}
            if single:
                item["Value"] = vals[0].to_json(units)
            else:
                item["Items"] = [v.to_json(units) for v in vals]
            item["UnitsAbbreviation"] = units
            out.append(item)
        except PIError as e:
            out.append({"WebId": w, "Errors": e.messages})
    return {"Links": {}, "Items": out}


@router.get("/value")
def value(request: Request, webId: list[str] = Query(default=[])):
    return _each(request, webId, lambda s, p: [data.current_value(s, p)], single=True)


@router.get("/end")
def end(request: Request, webId: list[str] = Query(default=[])):
    return _each(request, webId, lambda s, p: [data.end_value(s, p)], single=True)


@router.get("/recorded")
def recorded(request: Request, webId: list[str] = Query(default=[]), startTime: str = "*-1d", endTime: str = "*",
             maxCount: int = Query(1000, ge=1, le=150000)):
    start, stop = ptime(startTime, "startTime"), ptime(endTime, "endTime")
    return _each(request, webId, data.recorded, start, stop, maxCount, single=False)


@router.get("/interpolated")
def interpolated(request: Request, webId: list[str] = Query(default=[]), startTime: str = "*-1d",
                 endTime: str = "*", interval: str = "1h"):
    start, stop = ptime(startTime, "startTime"), ptime(endTime, "endTime")
    try:
        step = parse_interval(interval)
    except ValueError as e:
        raise PIError(400, f"interval: {e}") from None
    if abs((stop - start) / step) > 150000:
        raise PIError(400, "The requested interpolation would return more than 150000 values.")
    return _each(request, webId, data.interpolated, start, stop, step, single=False)


@router.get("/plot")
def plot(request: Request, webId: list[str] = Query(default=[]), startTime: str = "*-1d",
         endTime: str = "*", intervals: int = Query(24, ge=1, le=10000)):
    start, stop = ptime(startTime, "startTime"), ptime(endTime, "endTime")
    return _each(request, webId, data.plot, start, stop, intervals, single=False)


@router.post("/value")
async def post_value(request: Request, updateOption: str = "Replace", bufferOption: str = "BufferIfPossible"):
    body = await read_json(request, list)
    if not body:
        raise PIError(400, "At least one stream value is required.")
    results = []
    for entry in body:
        try:
            if not isinstance(entry, dict) or not isinstance(entry.get("Value"), dict):
                raise PIError(400, "Each item needs a WebId and a Value object.")
            err = (await run_in_threadpool(do_write, request, str(entry.get("WebId", "")), [entry["Value"]],
                                           updateOption))[0]
            results.append({"Status": 202, "Content": None} if err is None
                           else {"Status": 400, "Content": {"Errors": [err]}})
        except PIError as e:
            results.append({"Status": e.status, "Content": {"Errors": e.messages}})
    if all(r["Status"] == 202 for r in results):
        return Response(status_code=202)
    return JSONResponse({"Items": results}, status_code=207)
