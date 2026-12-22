"""Apply the `selectedFields` query parameter to every JSON response."""
from __future__ import annotations

import json

from fastapi import FastAPI, Request
from starlette.responses import Response

from .serializers import select_fields


def install_selected_fields(app: FastAPI) -> None:
    @app.middleware("http")
    async def _selected_fields(request: Request, call_next):
        response = await call_next(request)
        selected = next((v for k, v in request.query_params.items() if k.lower() == "selectedfields"), None)
        if (not selected or not 200 <= response.status_code < 300
                or not response.headers.get("content-type", "").startswith("application/json")):
            return response
        body = b"".join([chunk async for chunk in response.body_iterator])
        try:
            new_body = json.dumps(select_fields(json.loads(body), selected)).encode()
        except json.JSONDecodeError:
            new_body = body
        out = Response(new_body, status_code=response.status_code, media_type="application/json")
        out.raw_headers = [h for h in response.raw_headers if h[0].lower() != b"content-length"] + [
            (b"content-length", str(len(new_body)).encode())]
        return out
