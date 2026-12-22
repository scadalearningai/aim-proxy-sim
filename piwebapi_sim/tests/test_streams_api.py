FUTURE = {"startTime": "2029-12-31", "endTime": "2030-01-02"}


def test_value_shape(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/value").json()
    assert set(j) >= {"Timestamp", "Value", "UnitsAbbreviation", "Good", "Questionable", "Substituted", "Annotated"}
    assert j["UnitsAbbreviation"] == "%" and j["Timestamp"].endswith("Z")


def test_value_at_time(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/value", params={"time": "2026-12-01T00:00:30Z"}).json()
    assert j["Timestamp"] == "2026-12-01T00:00:00Z"


def test_recorded_defaults(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/recorded").json()
    assert j["UnitsAbbreviation"] == "%" and len(j["Items"]) == 1000   # *-1d @60s = 1441 samples, capped


def test_recorded_max_count(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/recorded", params={"startTime": "*-1h", "maxCount": 5}).json()
    assert len(j["Items"]) == 5


def test_write_without_timestamp_then_read(client, sin_webid):         # Review Focus 4
    assert client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Value": 42.5}).status_code == 202
    assert client.get(f"/piwebapi/streams/{sin_webid}/value").json()["Value"] == 42.5


def test_future_value_visible(client, sin_webid):                       # Review Focus 4
    client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Timestamp": "2030-01-01T00:00:00Z", "Value": 7})
    assert client.get(f"/piwebapi/streams/{sin_webid}/end").json()["Value"] == 7
    items = client.get(f"/piwebapi/streams/{sin_webid}/recorded", params=FUTURE).json()["Items"]
    assert [i["Value"] for i in items] == [7]


def test_post_value_bad_value_400(client, sin_webid):
    r = client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Value": "abc"})
    assert r.status_code == 400 and r.json()["Errors"]


def test_post_value_bad_update_option(client, sin_webid):
    r = client.post(f"/piwebapi/streams/{sin_webid}/value", params={"updateOption": "Nope"}, json={"Value": 1})
    assert r.status_code == 400


def test_post_recorded_all_ok(client, sin_webid):
    r = client.post(f"/piwebapi/streams/{sin_webid}/recorded",
                    json=[{"Timestamp": "2030-01-01T00:00:00Z", "Value": 1}, {"Timestamp": "2030-01-01T01:00:00Z", "Value": 2}])
    assert r.status_code == 202
    assert len(client.get(f"/piwebapi/streams/{sin_webid}/recorded", params=FUTURE).json()["Items"]) == 2


def test_post_recorded_partial_207(client, sin_webid):
    r = client.post(f"/piwebapi/streams/{sin_webid}/recorded",
                    json=[{"Timestamp": "*-1m", "Value": 1}, {"Timestamp": "bad", "Value": 2}])
    assert r.status_code == 207 and r.json()["Items"][1]["Status"] == 400
    assert r.json()["Items"][0]["Status"] == 202


def test_post_recorded_all_fail_400(client, sin_webid):
    r = client.post(f"/piwebapi/streams/{sin_webid}/recorded", json=[{"Timestamp": "bad", "Value": 2}])
    assert r.status_code == 400


def test_post_recorded_needs_array(client, sin_webid):
    assert client.post(f"/piwebapi/streams/{sin_webid}/recorded", json={"Value": 1}).status_code == 400


def test_remove_via_update_option(client, sin_webid):
    client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Timestamp": "2030-01-01T00:00:00Z", "Value": 7})
    r = client.post(f"/piwebapi/streams/{sin_webid}/recorded", params={"updateOption": "Remove"},
                    json=[{"Timestamp": "2030-01-01T00:00:00Z"}])
    assert r.status_code == 202
    assert client.get(f"/piwebapi/streams/{sin_webid}/recorded", params=FUTURE).json()["Items"] == []


def test_delete_recorded(client, sin_webid):
    client.post(f"/piwebapi/streams/{sin_webid}/value", json={"Timestamp": "2030-01-01T00:00:00Z", "Value": 7})
    assert client.delete(f"/piwebapi/streams/{sin_webid}/recorded", params=FUTURE).status_code == 204
    assert client.get(f"/piwebapi/streams/{sin_webid}/recorded", params=FUTURE).json()["Items"] == []


def test_delete_recorded_requires_range(client, sin_webid):
    assert client.delete(f"/piwebapi/streams/{sin_webid}/recorded").status_code == 400


def test_interpolated_count(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/interpolated",
                   params={"startTime": "*-2h", "endTime": "*", "interval": "30m"}).json()
    assert len(j["Items"]) == 5 and j["UnitsAbbreviation"] == "%"


def test_interpolated_bad_interval(client, sin_webid):
    r = client.get(f"/piwebapi/streams/{sin_webid}/interpolated", params={"interval": "0s"})
    assert r.status_code == 400


def test_plot(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/plot", params={"startTime": "*-4h", "intervals": 4}).json()
    assert 4 <= len(j["Items"]) <= 16


def test_digital_value_shape(client, pump_webid):
    v = client.get(f"/piwebapi/streams/{pump_webid}/value").json()["Value"]
    assert set(v) == {"Name", "Value", "IsSystem"} and v["Name"] in ("Off", "On")


def test_summary(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/summary",
                   params=[("summaryType", "Minimum"), ("summaryType", "Maximum")]).json()
    assert [i["Type"] for i in j["Items"]] == ["Minimum", "Maximum"]
    assert "Timestamp" in j["Items"][0]["Value"]


def test_summary_default_total(client, sin_webid):
    j = client.get(f"/piwebapi/streams/{sin_webid}/summary").json()
    assert [i["Type"] for i in j["Items"]] == ["Total"]


def test_summary_bad_type(client, sin_webid):
    assert client.get(f"/piwebapi/streams/{sin_webid}/summary", params={"summaryType": "Bogus"}).status_code == 400


def test_bad_time_400(client, sin_webid):
    assert client.get(f"/piwebapi/streams/{sin_webid}/recorded", params={"startTime": "nope"}).status_code == 400


def test_unknown_stream_404(client):
    from piwebapi_sim.webid import make_path_webid
    w = make_path_webid("point", "\\\\PISRV01\\ghost")
    assert client.get(f"/piwebapi/streams/{w}/value").status_code == 404


def test_path_only_stream(client):
    p = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid", "webIdType": "PathOnly"}).json()
    assert client.get(f"/piwebapi/streams/{p['WebId']}/value").status_code == 200
