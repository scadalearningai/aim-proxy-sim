"""Tests for AVEVA AIM simulator."""
from __future__ import annotations

import json

import jwt
from fastapi.testclient import TestClient

from aim_sim.app import create_app
from aim_sim.config import Settings


def _make_client() -> TestClient:
    return TestClient(create_app(Settings()))


def test_openid_configuration_and_jwks():
    with _make_client() as client:
        disc = client.get("/.well-known/openid-configuration")
        assert disc.status_code == 200
        body = disc.json()
        assert body["issuer"] == "http://localhost:8443"
        assert body["token_endpoint"] == "http://localhost:8443/connect/token"
        assert "client_credentials" in body["grant_types_supported"]

        jwks_resp = client.get("/.well-known/openid-configuration/jwks")
        assert jwks_resp.status_code == 200
        keys = jwks_resp.json()["keys"]
        assert len(keys) == 1
        assert keys[0]["kty"] == "RSA" and keys[0]["alg"] == "RS256"


def test_client_credentials_form_and_verify_rs256():
    with _make_client() as client:
        resp = client.post(
            "/connect/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "grafana-proxy",
                "client_secret": "grafana-proxy-secret",
                "scope": "piwebapi.read",
            },
        )
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["token_type"] == "Bearer"
        assert payload["expires_in"] == 60
        token = payload["access_token"]

        jwk = client.get("/.well-known/openid-configuration/jwks").json()["keys"][0]
        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))
        claims = jwt.decode(token, public_key, algorithms=["RS256"], audience="piwebapi-sim", issuer="http://localhost:8443")
        assert claims["sub"] == "AIM\\grafana-proxy"
        assert claims["roles"] == ["read", "write"]
        assert claims["scope"] == "piwebapi.read"


def test_client_credentials_basic_auth():
    with _make_client() as client:
        resp = client.post(
            "/connect/token",
            auth=("grafana-proxy", "grafana-proxy-secret"),
            data={"grant_type": "client_credentials"},
        )
        assert resp.status_code == 200
        assert resp.json()["access_token"]


def test_invalid_client_and_scope_rejected():
    with _make_client() as client:
        bad_secret = client.post(
            "/connect/token",
            data={"grant_type": "client_credentials", "client_id": "grafana-proxy", "client_secret": "wrong"},
        )
        assert bad_secret.status_code == 401
        assert bad_secret.json()["error"] == "invalid_client"

        bad_scope = client.post(
            "/connect/token",
            data={
                "grant_type": "client_credentials",
                "client_id": "grafana-proxy",
                "client_secret": "grafana-proxy-secret",
                "scope": "admin.all",
            },
        )
        assert bad_scope.status_code == 400
        assert bad_scope.json()["error"] == "invalid_scope"


def test_key_rotation_updates_jwks():
    with _make_client() as client:
        old_kid = client.get("/health").json()["kid"]
        rot = client.post("/simulator/rotate-key")
        assert rot.status_code == 200
        new_kid = rot.json()["kid"]
        assert new_kid != old_kid
        keys = client.get("/.well-known/openid-configuration/jwks").json()["keys"]
        assert [k["kid"] for k in keys] == [new_kid, old_kid]
