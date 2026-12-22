"""Regression tests for the final review findings (Important #1-#5)."""
import time

import pytest

PUMP = "\\\\AFSRV01\\Plant\\Area1\\Pump01"
BIG = int("1" + "0" * 400)


def _ds(client):
    return client.get("/piwebapi/dataservers").json()["Items"][0]["WebId"]


def _el(client):
    return client.get("/piwebapi/elements", params={"path": PUMP}).json()["WebId"]


def _assert_400(r):
    assert r.status_code == 400, (r.status_code, r.text)
    assert r.json()["Errors"]


# ---- #1 bad client input must be 400, never 500 ----------------------------
@pytest.mark.parametrize("params", [
    {"startTime": "*-100000000d"},
    {"startTime": "9999-12-31T00:00:00Z", "endTime": "9999-12-31T01:00:00Z"},
])
def test_recorded_time_overflow_400_or_ok(client, sin_webid, params):
    r = client.get(f"/piwebapi/streams/{sin_webid}/recorded", params=params)
    assert r.status_code in (200, 400)


def test_numeric_timestamp_400(client, sin_webid):
    _assert_400(client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Timestamp": 1700000000, "Value": 1}))


def test_numeric_timestamp_in_streamset_not_500(client, sin_webid):
    r = client.post("/piwebapi/streamsets/value", json=[{"WebId": sin_webid, "Value": {"Timestamp": 5, "Value": 1}}])
    assert r.status_code == 207 and r.json()["Items"][0]["Status"] == 400


def test_interpolated_end_of_calendar_ok(client, sin_webid):
    r = client.get(f"/piwebapi/streams/{sin_webid}/interpolated",
                   params={"startTime": "9999-12-31T00:00:00Z", "endTime": "9999-12-31T01:00:00Z"})
    assert r.status_code == 200 and len(r.json()["Items"]) == 2


def test_pre_1970_times(client, sin_webid):
    r = client.get(f"/piwebapi/streams/{sin_webid}/recorded",
                   params={"startTime": "1960-01-01T00:00:00Z", "endTime": "1960-01-01T00:05:00Z"})
    assert r.status_code == 200 and len(r.json()["Items"]) == 6
    v = client.get(f"/piwebapi/streams/{sin_webid}/value", params={"time": "1960-01-01T00:00:30Z"}).json()
    assert v["Timestamp"] == "1960-01-01T00:00:00Z"


def test_sub_microsecond_interval_400(client, sin_webid):
    _assert_400(client.get(f"/piwebapi/streams/{sin_webid}/interpolated", params={"interval": "0.0000001s"}))
    _assert_400(client.get("/piwebapi/streamsets/interpolated", params={"webId": sin_webid, "interval": "0.0000001s"}))


def test_huge_int_value_400(client, sin_webid):
    _assert_400(client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Value": BIG}))


@pytest.mark.parametrize("body", [
    {"Name": "x", "PointClass": None},
    {"Name": "g1", "Generator": [1]},
    {"Name": "g2", "Generator": {"type": "nope"}},
    {"Name": "i1", "Interval": "abc"},
    {"Name": "i2", "Interval": 0},
    {"Name": "d1", "PointType": "Digital", "DigitalStates": "On"},
    {"Name": 5},
])
def test_create_point_bad_fields_400(client, body):
    _assert_400(client.post(f"/piwebapi/dataservers/{_ds(client)}/points", json=body))


@pytest.mark.parametrize("body", [
    {"Name": "c", "DataReferencePlugIn": "PI Point", "ConfigString": 123},
    {"Name": "t", "Type": 5, "Value": 1},
    {"Name": "n", "Type": "Double", "Value": "NaN"},
    {"Name": "b", "Type": "Double", "Value": BIG},
    {"Name": "r", "DataReferencePlugIn": 7},
])
def test_create_attribute_bad_fields_400(client, body):
    _assert_400(client.post(f"/piwebapi/elements/{_el(client)}/attributes", json=body))


def test_static_attribute_nan_put_400(client):
    a = client.get("/piwebapi/attributes", params={"path": PUMP + "|RatedPower"}).json()
    _assert_400(client.put(a["Links"]["Value"], json={"Value": "inf"}))
    assert client.get(a["Links"]["Value"]).status_code == 200


@pytest.mark.parametrize("body", [{"1": "x"}, {"1": {"Method": "GET", "Resource": "/piwebapi", "Headers": [1]}},
                                  {"1": {"Method": "GET", "Resource": "/piwebapi", "ParentIds": "2"}}])
def test_batch_malformed_items(client, body):
    r = client.post("/piwebapi/batch", json=body)
    assert r.status_code == 207 and r.json()["1"]["Status"] == 400


def test_unhandled_error_uses_pi_format(settings):
    from fastapi.testclient import TestClient
    from piwebapi_sim.app import create_app
    app = create_app(settings)

    def boom():
        raise RuntimeError("kaboom")
    app.add_api_route("/piwebapi/boom", boom)
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.get("/piwebapi/boom")
        assert r.status_code == 500 and r.json()["Errors"]


# ---- #2 a failing sub-request must not sink the batch ------------------------
def test_batch_survives_sub_request_exception(settings):
    from fastapi.testclient import TestClient
    from piwebapi_sim.app import create_app
    app = create_app(settings)

    def boom():
        raise RuntimeError("kaboom")
    app.add_api_route("/piwebapi/boom", boom)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.auth = ("admin", "admin")
        r = c.post("/piwebapi/batch", json={"a": {"Method": "GET", "Resource": "/piwebapi/boom"},
                                            "b": {"Method": "GET", "Resource": "/piwebapi"}})
        assert r.status_code == 207
        assert r.json()["a"]["Status"] == 500 and r.json()["b"]["Status"] == 200


# ---- #3 bulk writes ----------------------------------------------------------
def test_bulk_write_is_fast(client, sin_webid):
    from datetime import datetime, timedelta
    base = datetime(2031, 1, 1)
    values = [{"Timestamp": (base + timedelta(seconds=i)).isoformat() + "Z", "Value": i} for i in range(2000)]
    t = time.perf_counter()
    r = client.post(f"/piwebapi/streams/{sin_webid}/recorded", json=values)
    assert r.status_code == 202 and time.perf_counter() - t < 2.0
    items = client.get(f"/piwebapi/streams/{sin_webid}/recorded",
                       params={"startTime": "2031-01-01", "endTime": "2031-01-02", "maxCount": 5000}).json()["Items"]
    assert len(items) == 2000


# ---- #4 plot / summary on fast points over long ranges ----------------------
RANGE = {"startTime": "2026-11-01T00:00:00Z", "endTime": "2026-12-01T00:00:00Z"}


def _speed(client):
    return client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\Pump01.Speed"}).json()["WebId"]


def test_plot_long_range_includes_newest_bucket(client):
    items = client.get(f"/piwebapi/streams/{_speed(client)}/plot", params={**RANGE, "intervals": 100}).json()["Items"]
    assert items[-1]["Timestamp"] >= "2026-11-30T16:48:00Z" and items[0]["Timestamp"] < "2026-11-01T07:12:00Z"


def test_summary_long_range_exact_count(client):
    j = client.get(f"/piwebapi/streams/{_speed(client)}/summary",
                   params=[*RANGE.items(), ("summaryType", "Count"), ("summaryType", "Average"),
                           ("summaryType", "Maximum")]).json()
    s = {i["Type"]: i["Value"]["Value"] for i in j["Items"]}
    assert s["Count"] == 259201 and 1420 <= s["Average"] <= 1480 and s["Maximum"] <= 1480


# ---- #5 interpolation speed --------------------------------------------------
def test_interpolated_many_values_fast(client):
    t = time.perf_counter()
    r = client.get(f"/piwebapi/streams/{_speed(client)}/interpolated",
                   params={"startTime": "2026-11-01T00:00:00Z", "endTime": "2026-11-02T00:00:00Z", "interval": "10s"})
    assert r.status_code == 200 and len(r.json()["Items"]) == 8641 and time.perf_counter() - t < 2.0
