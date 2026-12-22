"""Simulator utility endpoints (not part of the real PI Web API)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from ..auth import check_basic, issue_jwt, require_principal, unauthorized
from ..errors import PIError

MAX_TOKEN_TTL = 366 * 86400  # one year

token_router = APIRouter(prefix="/piwebapi/simulator", tags=["Simulator"])
router = APIRouter(prefix="/piwebapi/simulator", tags=["Simulator"], dependencies=[Depends(require_principal)])


class TokenRequest(BaseModel):
    username: str
    password: str
    expires_in: int | None = None


@token_router.post("/token")
def token(body: TokenRequest, request: Request):
    """Issue a Bearer JWT for a configured Basic user (OAuth password-grant style)."""
    settings = request.app.state.settings
    if "bearer" not in [s.lower() for s in settings.auth.enabled_schemes]:
        raise PIError(400, "Bearer authentication is disabled in the simulator configuration.")
    if body.expires_in is not None and not 0 < body.expires_in <= MAX_TOKEN_TTL:
        raise PIError(400, f"expires_in must be between 1 and {MAX_TOKEN_TTL} seconds.")
    import base64
    principal = check_basic(settings, base64.b64encode(f"{body.username}:{body.password}".encode()).decode())
    if principal is None:
        raise unauthorized(settings)
    tok, ttl = issue_jwt(settings, principal.name, sorted(principal.roles), body.expires_in)
    return {"access_token": tok, "token_type": "Bearer", "expires_in": ttl}


@router.post("/reset", status_code=204)
def reset(request: Request):
    """Restore the seed data (implemented fully once the store exists)."""
    store = getattr(request.app.state, "store", None)
    if store is not None:
        store.reset()
        from ..seed import load_seed
        load_seed(store, request.app.state.settings.seed_path, request.app.state.settings)
    return Response(status_code=204)
