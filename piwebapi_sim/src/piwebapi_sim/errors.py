"""PI Web API style errors: {"Errors": [...]}."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class PIError(Exception):
    def __init__(self, status: int, *messages: str, headers: list[tuple[str, str]] | None = None):
        super().__init__("; ".join(messages))
        self.status = status
        self.messages = list(messages) or ["An error occurred."]
        self.headers = headers or []


def error_response(status: int, messages: list[str], headers: list[tuple[str, str]] | None = None) -> JSONResponse:
    resp = JSONResponse({"Errors": messages}, status_code=status)
    for name, value in headers or []:
        resp.headers.append(name, value)
    return resp


_STATUS_TEXT = {
    404: "The requested resource was not found.",
    405: "The requested HTTP method is not allowed for this resource.",
}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(PIError)
    async def _pi_error(_: Request, exc: PIError):
        return error_response(exc.status, exc.messages, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        msgs = []
        for e in exc.errors():
            loc = ".".join(str(p) for p in e.get("loc", ()) if p not in ("body", "query", "path"))
            msgs.append(f"{loc}: {e.get('msg')}" if loc else str(e.get("msg")))
        return error_response(400, msgs or ["The request is invalid."])

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        return error_response(500, [f"Internal server error: {type(exc).__name__}: {exc}"])

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        msg = exc.detail if isinstance(exc.detail, str) and exc.detail not in ("Not Found", "Method Not Allowed") else None
        return error_response(exc.status_code, [msg or _STATUS_TEXT.get(exc.status_code, "Request failed.")])
