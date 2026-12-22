"""Configuration for the AVEVA AIM simulator."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class ClientConfig(BaseModel):
    """OAuth2 confidential client definition."""

    client_id: str
    client_secret: str
    subject: str | None = None
    audience: str = "piwebapi-sim"
    allowed_scopes: list[str] = Field(default_factory=lambda: ["piwebapi.read"])
    roles: list[str] = Field(default_factory=lambda: ["read"])


def _default_clients() -> list[ClientConfig]:
    return [
        ClientConfig(
            client_id="grafana-proxy",
            client_secret="grafana-proxy-secret",
            subject="AIM\\grafana-proxy",
            audience="piwebapi-sim",
            allowed_scopes=["piwebapi.read", "piwebapi.write"],
            roles=["read", "write"],
        )
    ]


class Settings(BaseModel):
    """Top-level AIM simulator settings."""

    issuer: str = "http://localhost:8443"
    default_ttl_seconds: int = 60
    clients: list[ClientConfig] = Field(default_factory=_default_clients)


def load_settings(path: str | Path | None = None) -> Settings:
    """Load settings from YAML file, applying AIM_ISSUER / AIM_TTL_SECONDS env overrides."""
    if path is not None and Path(path).is_file():
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        settings = Settings.model_validate(data)
    else:
        settings = Settings()

    if env_issuer := os.getenv("AIM_ISSUER"):
        settings.issuer = env_issuer.rstrip("/")
    if env_ttl := os.getenv("AIM_TTL_SECONDS"):
        settings.default_ttl_seconds = int(env_ttl)
    return settings
