"""FastAPI reverse proxy application for Grafana -> PI Web API."""
from __future__ import annotations

from contextlib import asynccontextmanager
import re

import httpx
from fastapi import FastAPI, Request, Response

from .config import Settings
from .token_manager import TokenManager

HOP_BY_HOP_HEADERS = {
    "host",
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-length",
}


def _filter_request_headers(headers: httpx.Headers | dict[str, str] | object) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in headers.items():  # type: ignore[union-attr]
        lk = k.lower()
        if lk in HOP_BY_HOP_HEADERS or lk == "authorization":
            continue
        out[k] = v
    return out


def _filter_response_headers(headers: httpx.Headers) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in HOP_BY_HOP_HEADERS}


def create_app(
    settings: Settings | None = None,
    aim_client: httpx.AsyncClient | None = None,
    upstream_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """Create the reverse proxy FastAPI application."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        owns_aim = aim_client is None
        owns_upstream = upstream_client is None
        a_client = aim_client or httpx.AsyncClient(verify=settings.aim.verify_ssl, timeout=10.0)
        u_client = upstream_client or httpx.AsyncClient(
            base_url=settings.upstream_url.rstrip("/"),
            verify=settings.upstream_verify_ssl,
            timeout=30.0,
        )
        app.state.token_manager = TokenManager(settings.aim, a_client)
        app.state.upstream_client = u_client
        try:
            yield
        finally:
            if owns_aim:
                await a_client.aclose()
            if owns_upstream:
                await u_client.aclose()

    app = FastAPI(title="PI Auth Reverse Proxy", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings

    @app.get("/proxy/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/proxy/status")
    def status(request: Request) -> dict[str, object]:
        tm: TokenManager = request.app.state.token_manager
        return {
            "upstream_url": settings.upstream_url,
            "aim_token_url": settings.aim.token_url,
            "client_id": settings.aim.client_id,
            "token": tm.status(),
        }

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"])
    async def proxy(path: str, request: Request) -> Response:
        tm: TokenManager = request.app.state.token_manager
        u_client: httpx.AsyncClient = request.app.state.upstream_client

        body = await request.body()
        headers = _filter_request_headers(request.headers)
        target_path = re.sub(r"/+", "/", f"/{path}" if path else "/")
        params = list(request.query_params.multi_items())

        async def _forward(token: str) -> httpx.Response:
            req_headers = {**headers, "Authorization": f"Bearer {token}"}
            return await u_client.request(
                method=request.method,
                url=target_path,
                params=params,
                content=body,
                headers=req_headers,
            )

        try:
            token = await tm.get_token()
            upstream_resp = await _forward(token)
            if upstream_resp.status_code == 401:
                token = await tm.get_token(force_refresh=True)
                upstream_resp = await _forward(token)
        except httpx.HTTPError as exc:
            return Response(content=f"Proxy upstream/auth error: {exc}", status_code=502)

        return Response(
            content=upstream_resp.content,
            status_code=upstream_resp.status_code,
            headers=_filter_response_headers(upstream_resp.headers),
        )

    return app
