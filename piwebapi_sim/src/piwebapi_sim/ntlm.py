"""Minimal NTLM message handling so Windows SSPI clients can finish a Negotiate handshake.

No cryptographic verification is done: the simulator only issues a well-formed
CHALLENGE (Type 2) and reads the user name from the AUTHENTICATE (Type 3) message.
"""
from __future__ import annotations

import os
import struct
import time

SIGNATURE = b"NTLMSSP\0"
CHALLENGE_FLAGS = 0xE2898215
_VERSION = bytes([0x06, 0x01, 0xB1, 0x1D, 0x00, 0x00, 0x00, 0x0F])
_HEADER_LEN = 56


def ntlm_message_type(token: bytes) -> int | None:
    if len(token) < 12 or token[:8] != SIGNATURE:
        return None
    return struct.unpack_from("<I", token, 8)[0]


def _av(av_id: int, value: bytes) -> bytes:
    return struct.pack("<HH", av_id, len(value)) + value


def build_ntlm_challenge(target: str = "SIM", computer: str = "PISIM") -> bytes:
    t, c = target.encode("utf-16-le"), computer.encode("utf-16-le")
    filetime = int((time.time() + 11644473600) * 10_000_000)
    info = (_av(2, t) + _av(1, c) + _av(4, t) + _av(3, c)
            + _av(7, struct.pack("<Q", filetime)) + _av(0, b""))
    name_off = _HEADER_LEN
    info_off = name_off + len(t)
    header = (SIGNATURE
              + struct.pack("<I", 2)
              + struct.pack("<HHI", len(t), len(t), name_off)
              + struct.pack("<I", CHALLENGE_FLAGS)
              + os.urandom(8)
              + b"\0" * 8
              + struct.pack("<HHI", len(info), len(info), info_off)
              + _VERSION)
    assert len(header) == _HEADER_LEN
    return header + t + info


def _field(token: bytes, pos: int) -> bytes:
    length, _, offset = struct.unpack_from("<HHI", token, pos)
    if offset + length > len(token):
        raise ValueError("NTLM field out of range")
    return token[offset:offset + length]


def parse_ntlm_authenticate(token: bytes) -> tuple[str, str]:
    if ntlm_message_type(token) != 3 or len(token) < 44:
        raise ValueError("not an NTLM AUTHENTICATE message")
    try:
        domain = _field(token, 28).decode("utf-16-le")
        user = _field(token, 36).decode("utf-16-le")
    except (struct.error, UnicodeDecodeError) as e:
        raise ValueError("malformed NTLM AUTHENTICATE message") from e
    return domain, user
