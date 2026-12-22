"""Tests for pi-auth-proxy token caching, refresh, and forwarding."""
from __future__ import annotations

import asyncio

import httpx
from fastapi.testclient import TestClient

from pi_auth_proxy.app import create_app
from pi_auth_proxy.config import AimConfig, Settings


def _make_mock_proxy(ttl_seconds: int = 60, reject_first_token: bool = False):
    token_calls = 0
    upstream_auth_headers: list[str] = []

    def aim_handler(request: httpx.Request) -> httpx.Response:
        nonlocal token_calls
        token_calls += 1
        return httpx.Response(
            200,
            json={"access_token": f"tok-{token_calls}", "token_type": "Bearer", "expires_in": ttl_seconds},
        )

    def upstream_handler(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "")
        upstream_auth_headers.append(auth)
        if reject_first_token and auth == "Bearer tok-1":
            return httpx.Response(401, json={"Errors": ["Expired"]})
        if request.method == "POST":
            return httpx.Response(200, json={"EchoMethod": "POST", "BodyLen": len(request.content)})
        return httpx.Response(200, json={"Path": request.url.path, "Auth": auth})

    aim_client = httpx.AsyncClient(transport=httpx.MockTransport(aim_handler))
    upstream_client = httpx.AsyncClient(
        base_url="http://piwebapi.local",
        transport=httpx.MockTransport(upstream_handler),
    )
    settings = Settings(
        upstream_url="http://piwebapi.local",
        aim=AimConfig(token_url="http://aim.local/connect/token", refresh_margin_seconds=15),
    )
    app = create_app(settings, aim_client=aim_client, upstream_client=upstream_client)
    return app, lambda: token_calls, upstream_auth_headers


def test_token_is_cached_across_requests():
    app, get_calls, auths = _make_mock_proxy()
    with TestClient(app) as client:
        r1 = client.get("/piwebapi/points")
        r2 = client.get("/piwebapi/dataservers")
        assert r1.status_code == 200 and r2.status_code == 200
        assert get_calls() == 1
        assert auths == ["Bearer tok-1", "Bearer tok-1"]

        status = client.get("/proxy/status").json()
        assert status["token"]["has_token"] is True
        assert status["token"]["fetch_count"] == 1


def test_reactive_refresh_on_401():
    app, get_calls, auths = _make_mock_proxy(reject_first_token=True)
    with TestClient(app) as client:
        r = client.get("/piwebapi/points")
        assert r.status_code == 200
        assert r.json()["Auth"] == "Bearer tok-2"
        assert get_calls() == 2
        assert auths == ["Bearer tok-1", "Bearer tok-2"]


def test_proactive_refresh_when_expired():
    app, get_calls, _ = _make_mock_proxy(ttl_seconds=0)
    with TestClient(app) as client:
        client.get("/piwebapi/points")
        client.get("/piwebapi/points")
        assert get_calls() == 2


def test_post_forwarding():
    app, _, _ = _make_mock_proxy()
    with TestClient(app) as client:
        r = client.post("/piwebapi/batch", json={"1": {"Method": "GET", "Resource": "/piwebapi"}})
        assert r.status_code == 200
        assert r.json()["EchoMethod"] == "POST"
        assert r.json()["BodyLen"] > 0


def test_concurrent_requests_single_token_fetch():
    app, get_calls, _ = _make_mock_proxy()

    async def _run():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://proxy.local") as c:
                resps = await asyncio.gather(*[c.get("/piwebapi/points") for _ in range(10)])
                assert all(r.status_code == 200 for r in resps)

    asyncio.run(_run())
    assert get_calls() == 1


def test_double_slash_path_is_normalized():
    app, _, _ = _make_mock_proxy()
    with TestClient(app) as client:
        r = client.get("/piwebapi//assetdatabases")
        assert r.status_code == 200
        assert r.json()["Path"] == "/piwebapi/assetdatabases"
