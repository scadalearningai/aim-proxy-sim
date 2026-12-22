"""Simulator configuration (loaded from config.yaml)."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class UserConfig(BaseModel):
    username: str
    password: str
    roles: list[str] = Field(default_factory=lambda: ["read"])


class BearerConfig(BaseModel):
    static_tokens: dict[str, str] = Field(default_factory=lambda: {"sim-static-token": "admin"})
    jwt_secret: str = "change-me-piwebapi-simulator-secret-key"
    jwt_audience: str = "piwebapi-sim"
    jwt_ttl_seconds: int = 3600
    jwks_url: str | None = None
    jwt_issuer: str | None = None
    jwks_cache_ttl_seconds: int = 300


class KerberosConfig(BaseModel):
    default_user: str = "SIM\\simuser"
    roles: list[str] = Field(default_factory=lambda: ["read", "write"])
    reject_tokens: list[str] = Field(default_factory=list)
    ntlm_handshake: bool = True


def _default_users() -> list[UserConfig]:
    return [
        UserConfig(username="admin", password="admin", roles=["read", "write"]),
        UserConfig(username="reader", password="reader", roles=["read"]),
    ]


class AuthConfig(BaseModel):
    enabled_schemes: list[str] = Field(default_factory=lambda: ["basic", "negotiate", "bearer"])
    anonymous: bool = False
    csrf_protection: bool = False
    users: list[UserConfig] = Field(default_factory=_default_users)
    bearer: BearerConfig = Field(default_factory=BearerConfig)
    kerberos: KerberosConfig = Field(default_factory=KerberosConfig)


class Settings(BaseModel):
    server_name: str = "PISRV01"
    af_server_name: str = "AFSRV01"
    db_path: str = "data/sim.db"
    seed_path: str = "seed.yaml"
    auth: AuthConfig = Field(default_factory=AuthConfig)


def load_settings(path: str | Path | None) -> Settings:
    """Load settings from a YAML file; None or a missing file gives defaults."""
    if path is None or not Path(path).is_file():
        settings = Settings()
    else:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        settings = Settings.model_validate(data)

    if env_jwks := os.getenv("PIWEBAPI_JWKS_URL"):
        settings.auth.bearer.jwks_url = env_jwks
    if env_issuer := os.getenv("PIWEBAPI_JWT_ISSUER"):
        settings.auth.bearer.jwt_issuer = env_issuer
    if env_aud := os.getenv("PIWEBAPI_JWT_AUDIENCE"):
        settings.auth.bearer.jwt_audience = env_aud
    return settings
