"""Regression tests for the minor findings deferred from the final review."""
import time

import jwt
import pytest

from tests.conftest import make_client

PUMP = "\\\\AFSRV01\\Plant\\Area1\\Pump01"
DS_PATH = "\\\\PISRV01"


def _ds(client):
    return client.get("/piwebapi/dataservers", params={"path": DS_PATH}).json()


def _point(client, name):
    return client.get("/piwebapi/points", params={"path": f"{DS_PATH}\\{name}"})


def _attr(client, path):
    return client.get("/piwebapi/attributes", params={"path": path}).json()


# 1. Good/Questionable flags must be real booleans ---------------------------
def test_good_flag_string_false_is_false(client, ramp_webid):
    r = client.post(f"/piwebapi/streams/{ramp_webid}/value",
                    json={"Timestamp": "2020-01-01T00:00:00Z", "Value": 1.5, "Good": "false",
                          "Questionable": "TRUE"})
    assert r.status_code == 202
    v = client.get(f"/piwebapi/streams/{ramp_webid}/recorded",
                   params={"startTime": "2020-01-01T00:00:00Z", "endTime": "2020-01-01T00:00:00Z"}).json()["Items"]
    assert v[0]["Good"] is False and v[0]["Questionable"] is True


def test_good_flag_garbage_is_rejected(client, ramp_webid):
    r = client.post(f"/piwebapi/streams/{ramp_webid}/value",
                    json={"Timestamp": "2020-01-01T00:00:00Z", "Value": 1.5, "Good": "nope"})
    assert r.status_code == 400 and "Good" in r.json()["Errors"][0]


# 2. Changing PointType resets the generator and the stored values -----------
def test_patch_point_type_resets_generator_and_values(client, ramp_webid):
    client.post(f"/piwebapi/streams/{ramp_webid}/value", json={"Timestamp": "*-1s", "Value": 12.5})
    assert client.patch(f"/piwebapi/points/{ramp_webid}", json={"PointType": "Digital"}).status_code == 204
    p = client.get(f"/piwebapi/points/{ramp_webid}").json()
    assert p["PointType"] == "Digital"
    vals = client.get(f"/piwebapi/streams/{ramp_webid}/recorded", params={"startTime": "*-1h"}).json()["Items"]
    assert vals and all(isinstance(v["Value"], dict) and v["Value"]["Name"] in ("Off", "On") for v in vals)


def test_patch_same_point_type_keeps_values(client, ramp_webid):
    client.post(f"/piwebapi/streams/{ramp_webid}/value", json={"Timestamp": "2020-01-01T00:00:00Z", "Value": 7.0})
    assert client.patch(f"/piwebapi/points/{ramp_webid}", json={"PointType": "float32"}).status_code == 204
    v = client.get(f"/piwebapi/streams/{ramp_webid}/recorded",
                   params={"startTime": "2020-01-01T00:00:00Z", "endTime": "2020-01-01T00:00:00Z"}).json()["Items"]
    assert v[0]["Value"] == 7.0


# 3. ConfigString ?pointid follows a renamed point ---------------------------
def test_config_string_pointid_survives_rename(client, ramp_webid):
    pid = next(i["Value"] for i in client.get(f"/piwebapi/points/{ramp_webid}/attributes").json()["Items"]
               if i["Name"] == "pointid")
    el = client.get("/piwebapi/elements", params={"path": PUMP}).json()
    r = client.post(el["Links"]["Attributes"], json={"Name": "FlowById", "DataReferencePlugIn": "PI Point",
                                                     "ConfigString": f"\\\\PISRV01\\ramp1?{pid}"})
    assert r.status_code == 201
    assert client.patch(f"/piwebapi/points/{ramp_webid}", json={"Name": "ramp1_renamed"}).status_code == 204
    a = _attr(client, PUMP + "|FlowById")
    assert client.get(a["Links"]["Point"]).json()["Name"] == "ramp1_renamed"
    assert client.get(a["Links"]["Value"]).status_code == 200


# 4. webIdType parameter name is case-insensitive ----------------------------
def test_webidtype_key_case_insensitive(client):
    j = client.get("/piwebapi/points", params={"path": f"{DS_PATH}\\sinusoid", "webidtype": "PathOnly"}).json()
    assert j["WebId"].startswith("P1")


# 5. /simulator/token validation ---------------------------------------------
@pytest.mark.parametrize("exp", [0, -10, 10**12])
def test_token_rejects_bad_expires_in(client, exp):
    r = client.post("/piwebapi/simulator/token", json={"username": "admin", "password": "admin", "expires_in": exp})
    assert r.status_code == 400


def test_token_honours_expires_in(client, settings):
    r = client.post("/piwebapi/simulator/token", json={"username": "admin", "password": "admin", "expires_in": 60})
    claims = jwt.decode(r.json()["access_token"], settings.auth.bearer.jwt_secret, algorithms=["HS256"],
                        audience=settings.auth.bearer.jwt_audience)
    assert r.json()["expires_in"] == 60 and claims["exp"] - int(time.time()) <= 60


def test_token_refused_when_bearer_disabled(settings):
    settings.auth.enabled_schemes = ["basic"]
    with make_client(settings) as c:
        r = c.post("/piwebapi/simulator/token", json={"username": "admin", "password": "admin"})
    assert r.status_code == 400 and "Bearer" in r.json()["Errors"][0]


# 6. latest_stored is a single read --------------------------------------------
def test_latest_stored_does_not_depend_on_second_read(store, monkeypatch):
    from datetime import datetime, timezone
    p = store.get_by_path("\\\\PISRV01\\ramp1")
    store.put_value(p.id, datetime(2030, 1, 1, tzinfo=timezone.utc), 3.0, {}, "Replace")
    # Simulate a concurrent delete between two queries: any second read sees nothing.
    monkeypatch.setattr(store, "stored_values", lambda *a, **k: [])
    v = store.latest_stored(p.id)
    assert v is not None and v.value == 3.0


# 7. Long ParentIds chains do not hit the recursion limit --------------------
def test_batch_long_parent_chain(client):
    n = 1500
    reqs = {"r0": {"Method": "GET", "Resource": "/piwebapi/system"}}
    for i in range(1, n):
        reqs[f"r{i}"] = {"Method": "GET", "Resource": "/piwebapi/system", "ParentIds": [f"r{i - 1}"]}
    reqs = dict(reversed(list(reqs.items())))  # children first: forces a deep parent walk
    r = client.post("/piwebapi/batch", json=reqs)
    assert r.status_code == 207
    assert len(r.json()) == n and all(v["Status"] == 200 for v in r.json().values())


# 8. Names with path separators / wildcards are rejected --------------------
@pytest.mark.parametrize("name", ["bad\\tag", "bad*tag", "bad?tag", "bad|tag"])
def test_point_name_with_invalid_chars(client, name):
    ds = _ds(client)
    assert client.post(ds["Links"]["Points"], json={"Name": name}).status_code == 400


def test_point_rename_with_invalid_chars(client, ramp_webid):
    assert client.patch(f"/piwebapi/points/{ramp_webid}", json={"Name": "a\\b"}).status_code == 400


@pytest.mark.parametrize("name", ["bad\\el", "bad|el"])
def test_element_name_with_invalid_chars(client, name):
    el = client.get("/piwebapi/elements", params={"path": PUMP}).json()
    assert client.post(el["Links"]["Elements"], json={"Name": name}).status_code == 400
    assert client.patch(el["Links"]["Self"], json={"Name": name}).status_code == 400


@pytest.mark.parametrize("name", ["bad|attr", "bad\\attr"])
def test_attribute_name_with_invalid_chars(client, name):
    el = client.get("/piwebapi/elements", params={"path": PUMP}).json()
    assert client.post(el["Links"]["Attributes"], json={"Name": name, "Value": 1}).status_code == 400


# 9. Seed static values are coerced to the attribute type ---------------------
def test_seed_static_double_is_float(client):
    v = client.get(_attr(client, PUMP + "|RatedPower")["Links"]["Value"]).json()["Value"]
    assert isinstance(v, float) and v == 75.0
