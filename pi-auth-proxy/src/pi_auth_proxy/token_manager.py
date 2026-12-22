"""Thread/async-safe OAuth2 client_credentials token cache and refresher."""
from __future__ import annotations

import asyncio
import time

import httpx

from .config import AimConfig


class TokenManager:
    """Fetches, caches, and proactively/reactively refreshes Bearer tokens from AIM."""

    def __init__(self, config: AimConfig, client: httpx.AsyncClient) -> None:
        self._cfg = config
        self._client = client
        self._lock = asyncio.Lock()
        self._access_token: str | None = None
        self._expires_at: float = 0.0
        self._last_refresh_epoch: float | None = None
        self._fetch_count: int = 0

    def _is_valid(self) -> bool:
        return self._access_token is not None and time.monotonic() < self._expires_at

    async def get_token(self, force_refresh: bool = False) -> str:
        """Return a valid access token, refreshing if missing, near expiry, or forced."""
        if not force_refresh and self._is_valid():
            return self._access_token  # type: ignore[return-value]

        previous_token = self._access_token
        async with self._lock:
            # Re-check after acquiring lock in case another coroutine already refreshed it.
            if not force_refresh and self._is_valid():
                return self._access_token  # type: ignore[return-value]
            if force_refresh and self._access_token != previous_token and self._is_valid():
                return self._access_token  # type: ignore[return-value]

            await self._fetch_token()
            return self._access_token  # type: ignore[return-value]

    async def _fetch_token(self) -> None:
        data = {
            "grant_type": "client_credentials",
            "client_id": self._cfg.client_id,
            "client_secret": self._cfg.client_secret,
        }
        if self._cfg.scope:
            data["scope"] = self._cfg.scope

        resp = await self._client.post(self._cfg.token_url, data=data)
        resp.raise_for_status()
        payload = resp.json()

        token = payload["access_token"]
        expires_in = float(payload.get("expires_in", 60))
        effective_margin = min(float(self._cfg.refresh_margin_seconds), expires_in * 0.2)
        self._access_token = token
        self._expires_at = time.monotonic() + max(0.0, expires_in - effective_margin)
        self._last_refresh_epoch = time.time()
        self._fetch_count += 1

    def status(self) -> dict[str, object]:
        """Return non-sensitive token cache status for observability."""
        remaining = max(0.0, self._expires_at - time.monotonic()) if self._access_token else 0.0
        return {
            "has_token": self._access_token is not None,
            "expires_in_remaining": round(remaining, 2),
            "fetch_count": self._fetch_count,
            "last_refresh_epoch": self._last_refresh_epoch,
        }
