import base64
import struct

from piwebapi_sim.ntlm import build_ntlm_challenge, ntlm_message_type, parse_ntlm_authenticate
from tests.conftest import make_client

TYPE1 = base64.b64decode("TlRMTVNTUAABAAAAB4IIogAAAAAAAAAAAAAAAAAAAAAKAGFKAAAADw==")


def make_type3(domain: str, user: str) -> str:
    d, u = domain.encode("utf-16-le"), user.encode("utf-16-le")
    hdr = bytearray(64)
    hdr[0:8] = b"NTLMSSP\0"
    struct.pack_into("<I", hdr, 8, 3)
    off = 64
    for pos in (12, 20, 44, 52):                       # Lm, Nt, Workstation, SessionKey: empty
        struct.pack_into("<HHI", hdr, pos, 0, 0, off)
    struct.pack_into("<HHI", hdr, 28, len(d), len(d), off)
    struct.pack_into("<HHI", hdr, 36, len(u), len(u), off + len(d))
    struct.pack_into("<I", hdr, 60, 0xE2888215)
    return base64.b64encode(bytes(hdr) + d + u).decode()


def test_message_type():
    assert ntlm_message_type(TYPE1) == 1
    assert ntlm_message_type(b"\x60\x82kerberos") is None


def test_challenge_layout():
    m = build_ntlm_challenge()
    assert m[:8] == b"NTLMSSP\0" and ntlm_message_type(m) == 2
    assert struct.unpack_from("<I", m, 20)[0] == 0xE2898215
    nlen, _, noff = struct.unpack_from("<HHI", m, 12)
    assert noff == 56 and m[noff:noff + nlen].decode("utf-16-le") == "SIM"
    tlen, _, toff = struct.unpack_from("<HHI", m, 40)
    assert toff + tlen == len(m)
    assert m[-4:] == b"\0\0\0\0"                        # MsvAvEOL


def test_challenge_is_random():
    assert build_ntlm_challenge()[24:32] != build_ntlm_challenge()[24:32]


def test_parse_type3():
    assert parse_ntlm_authenticate(base64.b64decode(make_type3("CORP", "budi"))) == ("CORP", "budi")


def test_type1_gets_challenge(anon_client):
    r = anon_client.get("/piwebapi", headers={"Authorization": "Negotiate " + base64.b64encode(TYPE1).decode()})
    assert r.status_code == 401
    ch = r.headers.get_list("www-authenticate")
    assert len(ch) == 1 and ch[0].startswith("Negotiate ")
    assert ntlm_message_type(base64.b64decode(ch[0].split()[1])) == 2


def test_type3_user_becomes_principal(anon_client):
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": "Negotiate " + make_type3("CORP", "budi")})
    assert r.status_code == 200 and r.json()["Name"] == "CORP\\budi"


def test_type3_without_user_uses_default(anon_client):
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": "Negotiate " + make_type3("", "")})
    assert r.json()["Name"] == "SIM\\simuser"


def test_ntlm_scheme_alias(anon_client):
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": "NTLM " + make_type3("CORP", "budi")})
    assert r.json()["Name"] == "CORP\\budi"


def test_truncated_type3_is_401(anon_client):
    bad = base64.b64encode(b"NTLMSSP\0\x03\0\0\0" + b"\xff" * 10).decode()
    assert anon_client.get("/piwebapi", headers={"Authorization": "Negotiate " + bad}).status_code == 401


def test_handshake_disabled_accepts_type1(settings):
    settings.auth.kerberos.ntlm_handshake = False
    with make_client(settings) as c:
        r = c.get("/piwebapi/system/userinfo", headers={"Authorization": "Negotiate " + base64.b64encode(TYPE1).decode()})
        assert r.json()["Name"] == "SIM\\simuser"
