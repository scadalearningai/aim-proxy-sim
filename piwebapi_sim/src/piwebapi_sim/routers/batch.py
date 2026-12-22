"""POST /batch: run several sub-requests, with ParentIds ordering and {0} parameter substitution."""
from __future__ import annotations

import json
import logging
import re
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..auth import require_principal
from ..errors import PIError
from ..lookup import read_json

router = APIRouter(prefix="/piwebapi", tags=["Batch"], dependencies=[Depends(require_principal)])
_log = logging.getLogger("uvicorn.error")

_STEP = re.compile(r"\.?([^.\[\]]+)|\[(\d+)\]")
FORWARD_HEADERS = ("authorization", "x-requested-with")


def _err(status: int, msg: str) -> dict:
    return {"Status": status, "Headers": {}, "Content": {"Errors": [msg]}}


def _shape_error(spec) -> str | None:
    if not isinstance(spec, dict):
        return "Each batch request must be an object."
    if not isinstance(spec.get("ParentIds") or [], list) or not all(
            isinstance(p, str) for p in spec.get("ParentIds") or []):
        return "ParentIds must be a list of request ids."
    if not isinstance(spec.get("Parameters") or [], list):
        return "Parameters must be a list."
    if not isinstance(spec.get("Headers") or {}, dict):
        return "Headers must be an object."
    if not isinstance(spec.get("Resource", ""), str) or not isinstance(spec.get("Method", "GET"), str):
        return "Method and Resource must be strings."
    return None


def _order(reqs: dict) -> tuple[list[str], dict[str, str]]:
    """Topological order; returns (order, {id: error}) for missing parents / cycles."""
    errors: dict[str, str] = {}
    for rid, spec in reqs.items():
        problem = _shape_error(spec)
        if problem:
            errors[rid] = problem
            continue
        for p in spec.get("ParentIds") or []:
            if p not in reqs:
                errors[rid] = f"Parent request '{p}' does not exist."
    order, state = [], {}

    def parents_of(rid: str) -> list[str]:
        spec = reqs[rid]
        ps = (spec.get("ParentIds") or []) if isinstance(spec, dict) and not _shape_error(spec) else []
        return [p for p in ps if p in reqs]

    # Iterative depth-first search: long ParentIds chains must not hit the recursion limit.
    for root in reqs:
        if root in state:
            continue
        path, pos, its = [root], {root: 0}, [iter(parents_of(root))]
        state[root] = "visiting"
        while path:
            p = next(its[-1], None)
            if p is None:
                rid = path.pop()
                its.pop()
                del pos[rid]
                state[rid] = "done"
                if rid not in errors:
                    order.append(rid)
            elif state.get(p) == "visiting":
                for r in path[pos[p]:]:
                    errors[r] = "Circular ParentIds reference."
            elif p not in state:
                state[p] = "visiting"
                pos[p] = len(path)
                path.append(p)
                its.append(iter(parents_of(p)))
    return [r for r in order if r not in errors], errors


def _param(expr: str, results: dict):
    if not isinstance(expr, str) or not expr.startswith("$."):
        raise ValueError(f"Unsupported parameter '{expr}'.")
    rid, _, rest = expr[2:].partition(".")
    if rid not in results:
        raise ValueError(f"Parameter '{expr}' references unknown request '{rid}'.")
    cur = results[rid]
    pos = 0
    for m in _STEP.finditer(rest):
        if m.start() != pos:
            raise ValueError(f"Invalid parameter path '{expr}'.")
        pos = m.end()
        key, idx = m.groups()
        try:
            if key is not None:
                cur = cur[key]
            else:
                cur = cur[int(idx)]
        except (KeyError, IndexError, TypeError):
            raise ValueError(f"Parameter '{expr}' did not resolve to a value.") from None
    if pos != len(rest):
        raise ValueError(f"Invalid parameter path '{expr}'.")
    return cur


def _fill(text: str, values: list) -> str:
    for i, v in enumerate(values):
        text = text.replace("{" + str(i) + "}", v if isinstance(v, str) else json.dumps(v))
    return text


@router.post("/batch")
async def batch(request: Request):
    reqs = await read_json(request)
    order, results = _order(reqs)
    results = {rid: _err(400, msg) for rid, msg in results.items()}
    fwd = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_HEADERS}
    transport = httpx.ASGITransport(app=request.app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url=str(request.base_url)) as client:
        for rid in order:
            spec = reqs[rid]
            if not isinstance(spec, dict):
                results[rid] = _err(400, "Each batch request must be an object.")
                continue
            if "RequestTemplate" in spec:
                results[rid] = _err(400, "RequestTemplate is not supported by the simulator.")
                continue
            parents = spec.get("ParentIds") or []
            if any(results[p]["Status"] >= 400 for p in parents):
                results[rid] = _err(409, "Parent request failed.")
                continue
            try:
                values = [_param(p, results) for p in spec.get("Parameters") or []]
            except ValueError as e:
                results[rid] = _err(400, str(e))
                continue
            resource = _fill(str(spec.get("Resource", "")), values)
            parts = urlsplit(resource)
            norm_path = re.sub(r"/+", "/", parts.path)
            target = norm_path + (f"?{parts.query}" if parts.query else "")
            content = spec.get("Content")
            if content is not None and not isinstance(content, str):
                content = json.dumps(content)
            if content is not None:
                content = _fill(content, values)
            headers = dict(fwd)
            headers.update({str(k): str(v) for k, v in (spec.get("Headers") or {}).items()})
            if content is not None:
                headers.setdefault("content-type", "application/json")
            resp = await client.request(str(spec.get("Method", "GET")).upper(), target, content=content,
                                        headers=headers)
            try:
                body = resp.json() if resp.content else None
            except ValueError:
                body = resp.text
            results[rid] = {"Status": resp.status_code,
                            "Headers": {k: v for k, v in resp.headers.items()
                                        if k.lower() in ("content-type", "location")},
                            "Content": body}
    for rid, res in results.items():
        if res.get("Status", 0) >= 400:
            _log.warning("batch sub-request %s (%s) -> %s: %s",
                         rid, reqs.get(rid, {}).get("Resource") if isinstance(reqs.get(rid), dict) else None,
                         res["Status"], res.get("Content"))
    return JSONResponse({rid: results[rid] for rid in reqs}, status_code=207)
