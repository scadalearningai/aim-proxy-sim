"""Ephemeral RSA-2048 keypair and JWKS manager for RS256 token signing."""
from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass

from cryptography.hazmat.primitives.asymmetric import rsa


def _b64url_uint(value: int) -> str:
    byte_len = max(1, (value.bit_length() + 7) // 8)
    raw = value.to_bytes(byte_len, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


@dataclass(frozen=True)
class RSAKeyPair:
    """RSA signing keypair with its public JWK representation."""

    kid: str
    private_key: rsa.RSAPrivateKey
    jwk: dict[str, str]


def _generate_keypair() -> RSAKeyPair:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_numbers = private_key.public_key().public_numbers()
    n_b64 = _b64url_uint(pub_numbers.n)
    e_b64 = _b64url_uint(pub_numbers.e)
    thumbprint_input = json.dumps({"e": e_b64, "kty": "RSA", "n": n_b64}, separators=(",", ":"), sort_keys=True)
    kid = base64.urlsafe_b64encode(hashlib.sha256(thumbprint_input.encode("ascii")).digest()[:16]).rstrip(b"=").decode("ascii")
    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": kid,
        "n": n_b64,
        "e": e_b64,
    }
    return RSAKeyPair(kid=kid, private_key=private_key, jwk=jwk)


class RSAKeyManager:
    """Manages active and recently rotated RSA signing keys."""

    def __init__(self) -> None:
        self._keys: list[RSAKeyPair] = [_generate_keypair()]

    @property
    def current(self) -> RSAKeyPair:
        return self._keys[0]

    def jwks(self) -> dict[str, list[dict[str, str]]]:
        return {"keys": [kp.jwk for kp in self._keys]}

    def rotate(self, keep_previous: bool = True) -> RSAKeyPair:
        new_key = _generate_keypair()
        self._keys = [new_key, self._keys[0]] if keep_previous else [new_key]
        return new_key
