"""Configuration for pi-auth-proxy."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class AimConfig(BaseModel):
    """AVEVA AIM OAuth2 client settings."""

    token_url: str = "http://localhost:8443/connect/token"
    client_id: str = "grafana-proxy"
    client_secret: str = "grafana-proxy-secret"
    scope: str = "piwebapi.read piwebapi.write"
    refresh_margin_seconds: int = 15
    verify_ssl: bool = False


class Settings(BaseModel):
    """Top-level reverse proxy settings."""

    upstream_url: str = "http://localhost:8445"
    upstream_verify_ssl: bool = False
    aim: AimConfig = Field(default_factory=AimConfig)


def _parse_bool(val: str) -> bool:
    return val.strip().lower() in {"1", "true", "yes", "on"}


def load_settings(path: str | Path | None = None) -> Settings:
    """Load settings from YAML file and apply PROXY_* environment variable overrides."""
    if path is not None and Path(path).is_file():
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        settings = Settings.model_validate(data)
    else:
        settings = Settings()

    if v := os.getenv("PROXY_UPSTREAM_URL"):
        settings.upstream_url = v.rstrip("/")
    if v := os.getenv("PROXY_UPSTREAM_VERIFY_SSL"):
        settings.upstream_verify_ssl = _parse_bool(v)
    if v := os.getenv("PROXY_AIM_TOKEN_URL"):
        settings.aim.token_url = v
    if v := os.getenv("PROXY_AIM_CLIENT_ID"):
        settings.aim.client_id = v
    if v := os.getenv("PROXY_AIM_CLIENT_SECRET"):
        settings.aim.client_secret = v
    if v := os.getenv("PROXY_AIM_SCOPE"):
        settings.aim.scope = v
    if v := os.getenv("PROXY_REFRESH_MARGIN_SECONDS"):
        settings.aim.refresh_margin_seconds = int(v)
    return settings
