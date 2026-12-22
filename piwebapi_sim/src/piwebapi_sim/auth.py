"""Authentication: Basic, Bearer (static + JWT HS256) and Negotiate (simulated Kerberos/NTLM)."""
from __future__ import annotations

import base64
import binascii
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
import jwt
from fastapi import Request

from .config import Settings
from .errors import PIError
from .ntlm import build_ntlm_challenge, ntlm_message_type, parse_ntlm_authenticate

REALM = "PI Web API Simulator"
DENIED = "Authorization has been denied for this request."
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass
class Principal:
    name: str
    scheme: Literal["basic", "bearer", "negotiate", "anonymous"]
    roles: set[str] = field(default_factory=set)


def challenges(settings: Settings) -> list[tuple[str, str]]:
    enabled = settings.auth.enabled_schemes
    out = []
    if "basic" in enabled:
        out.append(("WWW-Authenticate", f'Basic realm="{REALM}"'))
    if "negotiate" in enabled:
        out.append(("WWW-Authenticate", "Negotiate"))
    if "bearer" in enabled:
        out.append(("WWW-Authenticate", f'Bearer realm="{REALM}"'))
    return out


def unauthorized(settings: Settings) -> PIError:
    return PIError(401, DENIED, headers=challenges(settings))


def b64decode_strict(token: str) -> bytes:
    try:
        data = base64.b64decode(token, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("invalid base64") from None
    if not data:
        raise ValueError("empty token")
    return data


def check_basic(settings: Settings, token: str) -> Principal | None:
    try:
        user, sep, pwd = b64decode_strict(token).decode("utf-8").partition(":")
    except (ValueError, UnicodeDecodeError):
        return None
    if not sep:
        return None
    for u in settings.auth.users:
        if u.username.lower() == user.lower() and u.password == pwd:
            return Principal(u.username, "basic", set(u.roles))
    return None


def _roles_for(settings: Settings, username: str) -> set[str]:
    for u in settings.auth.users:
        if u.username.lower() == username.lower():
            return set(u.roles)
    return {"read", "write"}


def issue_jwt(settings: Settings, username: str, roles: list[str], expires_in: int | None = None) -> tuple[str, int]:
    ttl = expires_in or settings.auth.bearer.jwt_ttl_seconds
    claims = {"sub": username, "roles": roles, "aud": settings.auth.bearer.jwt_audience,
              "iat": int(time.time()), "exp": int(time.time()) + ttl}
    return jwt.encode(claims, settings.auth.bearer.jwt_secret, algorithm="HS256"), ttl


_JWKS_LOCK = threading.Lock()
_JWKS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _get_jwks_key(jwks_url: str, kid: str | None, ttl_seconds: int) -> Any | None:
    """Fetch and cache RSA public keys from a JWKS endpoint, refreshing on unknown kid."""
    now = time.monotonic()
    with _JWKS_LOCK:
        entry = _JWKS_CACHE.get(jwks_url)
        if entry is not None and (now - entry[0]) < ttl_seconds:
            keys = entry[1]
            if kid and kid in keys:
                return keys[kid]
            if not kid and len(keys) == 1:
                return next(iter(keys.values()))

    try:
        resp = httpx.get(jwks_url, timeout=5.0)
        resp.raise_for_status()
        jwks_data = resp.json()
    except (httpx.HTTPError, ValueError):
        return None

    parsed: dict[str, Any] = {}
    for jwk in jwks_data.get("keys", []):
        if jwk.get("kty") == "RSA" and "kid" in jwk:
            parsed[jwk["kid"]] = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))

    with _JWKS_LOCK:
        _JWKS_CACHE[jwks_url] = (time.monotonic(), parsed)

    if kid:
        return parsed.get(kid)
    return next(iter(parsed.values())) if len(parsed) == 1 else None


def check_bearer(settings: Settings, token: str) -> Principal | None:
    cfg = settings.auth.bearer
    if token in cfg.static_tokens:
        user = cfg.static_tokens[token]
        return Principal(user, "bearer", _roles_for(settings, user))
    try:
        header = jwt.get_unverified_header(token)
        alg = header.get("alg")
        if alg == "RS256" and cfg.jwks_url:
            key = _get_jwks_key(cfg.jwks_url, header.get("kid"), cfg.jwks_cache_ttl_seconds)
            if key is None:
                return None
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=cfg.jwt_audience,
                issuer=cfg.jwt_issuer,
                options={"require": ["exp", "sub"]},
            )
        else:
            claims = jwt.decode(
                token,
                cfg.jwt_secret,
                algorithms=["HS256"],
                audience=cfg.jwt_audience,
                options={"require": ["exp", "sub"]},
            )
    except jwt.PyJWTError:
        return None
    roles = claims.get("roles")
    return Principal(str(claims["sub"]), "bearer", set(roles) if isinstance(roles, list) else {"read"})


def check_negotiate(settings: Settings, token: str, scheme_name: str = "Negotiate") -> Principal | None:
    """Simulated Kerberos: any well-formed base64 token not in reject_tokens is accepted.

    NTLM tokens (Windows SSPI fallback without a KDC) get a Type 2 challenge for a Type 1
    message, and the Type 3 user name becomes the principal.
    """
    cfg = settings.auth.kerberos
    try:
        raw = b64decode_strict(token)
    except ValueError:
        return None
    if token in cfg.reject_tokens:
        return None
    mtype = ntlm_message_type(raw)
    if cfg.ntlm_handshake and mtype is not None:
        if mtype == 1:
            challenge = base64.b64encode(build_ntlm_challenge()).decode()
            raise PIError(401, DENIED, headers=[("WWW-Authenticate", f"{scheme_name} {challenge}")])
        if mtype != 3:
            return None
        try:
            domain, user = parse_ntlm_authenticate(raw)
        except ValueError:
            return None
        if user:
            name = f"{domain}\\{user}" if domain else user
            return Principal(name, "negotiate", set(cfg.roles))
    return Principal(cfg.default_user, "negotiate", set(cfg.roles))


def authenticate(request: Request, settings: Settings) -> Principal:
    header = request.headers.get("authorization", "").strip()
    if not header:
        if settings.auth.anonymous:
            return Principal("Anonymous", "anonymous", {"read", "write"})
        raise unauthorized(settings)
    scheme, _, token = header.partition(" ")
    scheme_name, token = scheme, token.strip()
    scheme = "negotiate" if scheme.lower() == "ntlm" else scheme.lower()
    if scheme not in settings.auth.enabled_schemes or not token:
        raise unauthorized(settings)
    if scheme == "negotiate":
        principal = check_negotiate(settings, token, scheme_name)
    else:
        checker = {"basic": check_basic, "bearer": check_bearer}.get(scheme)
        principal = checker(settings, token) if checker else None
    if principal is None:
        raise unauthorized(settings)
    return principal


async def require_principal(request: Request) -> Principal:
    settings: Settings = request.app.state.settings
    principal = authenticate(request, settings)
    request.state.principal = principal
    if request.method.upper() not in SAFE_METHODS:
        # /batch is a POST that may only read: each sub-request enforces the write role itself.
        is_batch = request.url.path.rstrip("/").lower().endswith("/piwebapi/batch")
        if "write" not in principal.roles and not is_batch:
            raise PIError(403, f"User '{principal.name}' is not authorized to write.")
        if (settings.auth.csrf_protection and principal.scheme in ("basic", "negotiate")
                and not request.headers.get("x-requested-with")):
            raise PIError(403, "Missing X-Requested-With header.")
    return principal
