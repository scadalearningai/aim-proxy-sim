"""FastAPI application for the AVEVA AIM OAuth2/OIDC simulator."""
from __future__ import annotations

import base64
import binascii
import secrets
import time
import uuid

from urllib.parse import parse_qs

import jwt
from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse

from .config import ClientConfig, Settings
from .keys import RSAKeyManager


def _oauth_error(status: int, error: str, description: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": error, "error_description": description},
        headers={"Cache-Control": "no-store"},
    )


def _extract_client_credentials(
    authorization: str | None,
    form_client_id: str | None,
    form_client_secret: str | None,
) -> tuple[str, str] | None:
    if authorization:
        scheme, _, encoded = authorization.partition(" ")
        if scheme.lower() == "basic" and encoded:
            try:
                decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError):
                return None
            cid, sep, csec = decoded.partition(":")
            if sep and cid:
                return cid, csec
            return None
    if form_client_id and form_client_secret is not None:
        return form_client_id, form_client_secret
    return None


def _authenticate_client(settings: Settings, client_id: str, client_secret: str) -> ClientConfig | None:
    for client in settings.clients:
        if client.client_id == client_id and secrets.compare_digest(client.client_secret, client_secret):
            return client
    return None


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the AVEVA AIM simulator FastAPI application."""
    settings = settings or Settings()
    key_manager = RSAKeyManager()
    app = FastAPI(title="AVEVA AIM Simulator", version="0.1.0")
    app.state.settings = settings
    app.state.key_manager = key_manager

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "issuer": settings.issuer, "kid": key_manager.current.kid}

    @app.get("/.well-known/openid-configuration")
    def openid_configuration(request: Request) -> dict[str, object]:
        base = settings.issuer.rstrip("/") or str(request.base_url).rstrip("/")
        scopes = sorted({s for c in settings.clients for s in c.allowed_scopes})
        return {
            "issuer": base,
            "token_endpoint": f"{base}/connect/token",
            "jwks_uri": f"{base}/.well-known/openid-configuration/jwks",
            "grant_types_supported": ["client_credentials"],
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "scopes_supported": scopes,
        }

    @app.get("/.well-known/openid-configuration/jwks")
    @app.get("/jwks.json")
    def jwks() -> dict[str, list[dict[str, str]]]:
        return key_manager.jwks()

    @app.post("/connect/token")
    async def token(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> JSONResponse:
        raw_body = (await request.body()).decode("utf-8", errors="replace")
        form = {k: v[0] for k, v in parse_qs(raw_body, keep_blank_values=True).items()}
        grant_type = form.get("grant_type")
        client_id = form.get("client_id")
        client_secret = form.get("client_secret")
        scope = form.get("scope")

        if grant_type != "client_credentials":
            return _oauth_error(400, "unsupported_grant_type", "Only client_credentials is supported.")

        creds = _extract_client_credentials(authorization, client_id, client_secret)
        if creds is None:
            return _oauth_error(401, "invalid_client", "Missing or malformed client credentials.")

        client = _authenticate_client(settings, creds[0], creds[1])
        if client is None:
            return _oauth_error(401, "invalid_client", "Invalid client_id or client_secret.")

        requested_scopes = scope.split() if scope else list(client.allowed_scopes)
        if not set(requested_scopes).issubset(set(client.allowed_scopes)):
            return _oauth_error(400, "invalid_scope", "Requested scope is not allowed for this client.")

        now = int(time.time())
        ttl = settings.default_ttl_seconds
        kp = key_manager.current
        claims = {
            "iss": settings.issuer.rstrip("/"),
            "sub": client.subject or client.client_id,
            "aud": client.audience,
            "client_id": client.client_id,
            "scope": " ".join(requested_scopes),
            "roles": list(client.roles),
            "iat": now,
            "exp": now + ttl,
            "jti": str(uuid.uuid4()),
        }
        encoded = jwt.encode(claims, kp.private_key, algorithm="RS256", headers={"kid": kp.kid})
        return JSONResponse(
            status_code=200,
            content={
                "access_token": encoded,
                "token_type": "Bearer",
                "expires_in": ttl,
                "scope": claims["scope"],
            },
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

    @app.post("/simulator/rotate-key")
    def rotate_key(keep_previous: bool = Query(default=True)) -> dict[str, str]:
        kp = key_manager.rotate(keep_previous=keep_previous)
        return {"kid": kp.kid}

    return app
