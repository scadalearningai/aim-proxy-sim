"""WebId 2.0-style identifiers.

Full:      "F1" + marker + b64url(uuid bytes) + b64url(UPPER path without leading "\\\\")
Path-Only: "P1" + marker + b64url(UPPER path without leading "\\\\")
"""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from uuid import UUID

KINDS: dict[str, str] = {
    "dataserver": "DS",
    "point": "DP",
    "assetserver": "RS",
    "assetdatabase": "RD",
    "element": "Em",
    "attribute": "AbE",
}
_BY_MARKER = sorted(((m, k) for k, m in KINDS.items()), key=lambda x: -len(x[0]))


@dataclass(frozen=True)
class WebIdInfo:
    kind: str
    uid: UUID | None
    path: str


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    if not text or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in text):
        raise ValueError("bad base64")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError):
        raise ValueError("bad base64") from None


def _encode_path(path: str) -> str:
    return _b64(path.lstrip("\\").upper().encode("utf-8"))


def make_webid(kind: str, uid: UUID, path: str) -> str:
    return "F1" + KINDS[kind] + _b64(uid.bytes) + _encode_path(path)


def make_path_webid(kind: str, path: str) -> str:
    return "P1" + KINDS[kind] + _encode_path(path)


def parse_webid(webid: str) -> WebIdInfo:
    err = ValueError(f"Unknown or invalid WebID format: '{webid}'.")
    if not webid or webid[:2] not in ("F1", "P1"):
        raise err
    rest = webid[2:]
    for marker, kind in _BY_MARKER:
        if rest.startswith(marker):
            body = rest[len(marker):]
            break
    else:
        raise err
    try:
        if webid[0] == "F":
            if len(body) <= 22:
                raise err
            uid = UUID(bytes=_unb64(body[:22]))
            path_b = _unb64(body[22:])
        else:
            uid = None
            path_b = _unb64(body)
        path = path_b.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        raise err from None
    if not path:
        raise err
    return WebIdInfo(kind, uid, "\\\\" + path.upper())
