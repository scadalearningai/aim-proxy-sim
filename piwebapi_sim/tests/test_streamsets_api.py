def test_streamset_value(client, sin_webid, ramp_webid):
    j = client.get("/piwebapi/streamsets/value", params=[("webId", sin_webid), ("webId", ramp_webid)]).json()
    assert [i["Name"] for i in j["Items"]] == ["sinusoid", "ramp1"]
    item = j["Items"][0]
    assert item["WebId"] == sin_webid and item["Path"] == "\\\\PISRV01\\sinusoid"
    assert "Timestamp" in item["Value"] and item["UnitsAbbreviation"] == "%"


def test_streamset_one_bad(client, sin_webid):
    r = client.get("/piwebapi/streamsets/value", params=[("webId", sin_webid), ("webId", "F1DPbad")])
    assert r.status_code == 200 and "Errors" in r.json()["Items"][1]
    assert "Value" in r.json()["Items"][0]


def test_streamset_missing_webid_400(client):
    assert client.get("/piwebapi/streamsets/value").status_code == 400


def test_streamset_recorded(client, sin_webid, ramp_webid):
    j = client.get("/piwebapi/streamsets/recorded",
                   params=[("webId", sin_webid), ("webId", ramp_webid), ("startTime", "*-1h"), ("maxCount", "10")]).json()
    assert len(j["Items"]) == 2 and len(j["Items"][1]["Items"]) == 10


def test_streamset_interpolated(client, sin_webid):
    j = client.get("/piwebapi/streamsets/interpolated",
                   params=[("webId", sin_webid), ("startTime", "*-2h"), ("interval", "1h")]).json()
    assert len(j["Items"][0]["Items"]) == 3


def test_streamset_end(client, sin_webid):
    j = client.get("/piwebapi/streamsets/end", params={"webId": sin_webid}).json()
    assert "Timestamp" in j["Items"][0]["Value"]


def test_streamset_post_ok(client, sin_webid, ramp_webid):
    r = client.post("/piwebapi/streamsets/value", json=[
        {"WebId": sin_webid, "Value": {"Timestamp": "2030-01-01T00:00:00Z", "Value": 1}},
        {"WebId": ramp_webid, "Value": {"Timestamp": "2030-01-01T00:00:00Z", "Value": 2}}])
    assert r.status_code == 202
    assert client.get(f"/piwebapi/streams/{ramp_webid}/end").json()["Value"] == 2


def test_streamset_post_partial(client, sin_webid):
    r = client.post("/piwebapi/streamsets/value", json=[{"WebId": sin_webid, "Value": {"Value": 1}},
                                                        {"WebId": "nope", "Value": {"Value": 2}}])
    assert r.status_code == 207
    items = r.json()["Items"]
    assert items[0]["Status"] == 202 and items[1]["Status"] == 400 and items[1]["Content"]["Errors"]


def test_streamset_plot(client, sin_webid, ramp_webid):
    r = client.get("/piwebapi/streamsets/plot", params=[("webId", sin_webid), ("webId", ramp_webid),
                                                        ("startTime", "*-1h"), ("endTime", "*"), ("intervals", "10")])
    assert r.status_code == 200
    items = r.json()["Items"]
    assert len(items) == 2
    assert len(items[0]["Items"]) > 0 and len(items[1]["Items"]) > 0
