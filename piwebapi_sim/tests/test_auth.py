import jwt
import pytest

from tests.conftest import make_client

EXPIRED_JWT = jwt.encode({"sub": "admin", "aud": "piwebapi-sim", "exp": 1}, "change-me-piwebapi-simulator-secret-key", "HS256")
KRB = "YIIBhgYGKwYBBQUCoIIBejCCAXY="


def test_no_auth_401_with_three_challenges(anon_client):
    r = anon_client.get("/piwebapi")
    assert r.status_code == 401
    assert r.headers.get_list("www-authenticate") == [
        'Basic realm="PI Web API Simulator"', "Negotiate", 'Bearer realm="PI Web API Simulator"']
    assert r.json() == {"Errors": ["Authorization has been denied for this request."]}


def test_basic_ok(client):
    assert client.get("/piwebapi/system/userinfo").json()["Name"] == "admin"


def test_basic_wrong_password(anon_client):
    assert anon_client.get("/piwebapi", auth=("admin", "x")).status_code == 401


def test_static_bearer(anon_client):
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": "Bearer sim-static-token"})
    assert r.json()["Name"] == "admin" and r.json()["IdentityType"] == "GenericIdentity"


def test_jwt_from_token_endpoint(anon_client):
    r = anon_client.post("/piwebapi/simulator/token", json={"username": "reader", "password": "reader"})
    assert r.status_code == 200 and r.json()["token_type"] == "Bearer" and r.json()["expires_in"] == 3600
    tok = r.json()["access_token"]
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": f"Bearer {tok}"})
    assert r.json()["Name"] == "reader"


def test_token_endpoint_bad_credentials(anon_client):
    r = anon_client.post("/piwebapi/simulator/token", json={"username": "reader", "password": "nope"})
    assert r.status_code == 401 and "Errors" in r.json()


def test_negotiate_kerberos_sim(anon_client):
    r = anon_client.get("/piwebapi/system/userinfo", headers={"Authorization": f"Negotiate {KRB}"})
    j = r.json()
    assert j["Name"] == "SIM\\simuser" and j["IdentityType"] == "WindowsIdentity" and j["IsAuthenticated"] is True


def test_negotiate_reject_tokens(settings):
    settings.auth.kerberos.reject_tokens = [KRB]
    with make_client(settings) as c:
        assert c.get("/piwebapi", headers={"Authorization": f"Negotiate {KRB}"}).status_code == 401


@pytest.mark.parametrize("hdr", [
    "Basic !!!", "Basic", "Basic Zm9v", "Negotiate", "Negotiate @@@", "Bearer", "Bearer not.a.jwt",
    "Digest abc", "Bearer " + EXPIRED_JWT, "garbage",
])
def test_malformed_auth_is_401(anon_client, hdr):          # Review Focus 5
    r = anon_client.get("/piwebapi", headers={"Authorization": hdr})
    assert r.status_code == 401 and "Errors" in r.json()


def test_reader_can_read(anon_client):
    assert anon_client.get("/piwebapi", auth=("reader", "reader")).status_code == 200


def test_reader_cannot_write(anon_client):
    r = anon_client.post("/piwebapi/simulator/reset", auth=("reader", "reader"))
    assert r.status_code == 403 and "Errors" in r.json()


def test_admin_can_write(client):
    assert client.post("/piwebapi/simulator/reset").status_code == 204


def test_csrf_required_when_enabled(settings):
    settings.auth.csrf_protection = True
    with make_client(settings, ("admin", "admin")) as c:
        assert c.post("/piwebapi/simulator/reset").status_code == 403
        assert c.post("/piwebapi/simulator/reset", headers={"X-Requested-With": "x"}).status_code == 204
        assert c.get("/piwebapi").status_code == 200


def test_csrf_not_applied_to_bearer(settings):
    settings.auth.csrf_protection = True
    with make_client(settings) as c:
        r = c.post("/piwebapi/simulator/reset", headers={"Authorization": "Bearer sim-static-token"})
        assert r.status_code == 204


def test_disabled_scheme(settings):
    settings.auth.enabled_schemes = ["bearer"]
    with make_client(settings) as c:
        r = c.get("/piwebapi", auth=("admin", "admin"))
        assert r.status_code == 401
        assert r.headers.get_list("www-authenticate") == ['Bearer realm="PI Web API Simulator"']


def test_anonymous_mode(settings):
    settings.auth.anonymous = True
    with make_client(settings) as c:
        assert c.get("/piwebapi/system/userinfo").json()["Name"] == "Anonymous"


def test_rs256_jwks_bearer(settings, monkeypatch):
    import base64
    import json
    import time
    from cryptography.hazmat.primitives.asymmetric import rsa
    import piwebapi_sim.auth as auth_mod

    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = priv.public_key().public_numbers()

    def _b64(val: int) -> str:
        return base64.urlsafe_b64encode(val.to_bytes((val.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()

    jwk = {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": "test-kid-1", "n": _b64(pub.n), "e": _b64(pub.e)}

    class _FakeResp:
        def raise_for_status(self): ...
        def json(self):
            return {"keys": [jwk]}

    auth_mod._JWKS_CACHE.clear()
    monkeypatch.setattr(auth_mod.httpx, "get", lambda url, timeout=5.0: _FakeResp())

    settings.auth.bearer.jwks_url = "http://aim-sim.local/.well-known/openid-configuration/jwks"
    settings.auth.bearer.jwt_issuer = "http://aim-sim.local"

    now = int(time.time())
    tok = jwt.encode(
        {"sub": "AIM\\grafana-proxy", "roles": ["read", "write"], "aud": "piwebapi-sim",
         "iss": "http://aim-sim.local", "iat": now, "exp": now + 60},
        priv,
        algorithm="RS256",
        headers={"kid": "test-kid-1"},
    )
    bad_iss = jwt.encode(
        {"sub": "AIM\\grafana-proxy", "roles": ["read"], "aud": "piwebapi-sim",
         "iss": "http://wrong-issuer", "iat": now, "exp": now + 60},
        priv,
        algorithm="RS256",
        headers={"kid": "test-kid-1"},
    )

    with make_client(settings) as c:
        r = c.get("/piwebapi/system/userinfo", headers={"Authorization": f"Bearer {tok}"})
        assert r.status_code == 200
        assert r.json()["Name"] == "AIM\\grafana-proxy"
        assert c.get("/piwebapi/system/userinfo", headers={"Authorization": f"Bearer {bad_iss}"}).status_code == 401
