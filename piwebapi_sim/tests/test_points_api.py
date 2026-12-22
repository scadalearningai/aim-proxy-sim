from piwebapi_sim.webid import make_path_webid


def test_list_dataservers(client):
    j = client.get("/piwebapi/dataservers").json()
    ds = j["Items"][0]
    assert ds["Name"] == "PISRV01" and ds["Path"] == "\\\\PISRV01" and ds["WebId"].startswith("F1DS")
    assert ds["IsConnected"] is True and ds["ServerVersion"] == "3.4.445.688"
    assert j["Links"]["Self"].endswith("/piwebapi/dataservers")


def test_dataserver_by_path_and_webid(client):
    ds = client.get("/piwebapi/dataservers", params={"path": "\\\\pisrv01"}).json()
    assert ds["Name"] == "PISRV01"
    assert client.get(ds["Links"]["Self"]).json()["WebId"] == ds["WebId"]


def test_list_points_filter(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    names = [p["Name"] for p in client.get(ds["Links"]["Points"], params={"nameFilter": "s*"}).json()["Items"]]
    assert names == ["sinusoid", "step1"]


def test_list_points_paging(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    items = client.get(ds["Links"]["Points"], params={"startIndex": 1, "maxCount": 2}).json()["Items"]
    assert len(items) == 2


def test_point_shape(client):
    p = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid"}).json()
    assert p["PointClass"] == "classic" and p["PointType"] == "Float32" and p["EngineeringUnits"] == "%"
    assert isinstance(p["Id"], int) and p["Descriptor"] == "12 Hour Sine Wave"
    for k in ("Self", "DataServer", "Attributes", "InterpolatedData", "RecordedData", "PlotData",
              "SummaryData", "Value", "EndValue"):
        assert k in p["Links"]
    assert p["Links"]["Value"].endswith(f"/piwebapi/streams/{p['WebId']}/value")


def test_point_by_encoded_path_any_case(client):                       # Review Focus 1
    r = client.get("/piwebapi/points?path=%5C%5Cpisrv01%5CSINUSOID")
    assert r.status_code == 200 and r.json()["Name"] == "sinusoid" and r.json()["WebId"].startswith("F1DP")


def test_point_path_not_found(client):
    r = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\nope"})
    assert r.status_code == 404 and r.json()["Errors"]


def test_create_patch_put_delete_point(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    r = client.post(f"/piwebapi/dataservers/{ds['WebId']}/points",
                    json={"Name": "new1", "PointType": "Float32", "EngineeringUnits": "bar"})
    assert r.status_code == 201
    loc = r.headers["location"]
    assert client.get(loc).json()["EngineeringUnits"] == "bar"
    assert client.patch(loc, json={"Descriptor": "d"}).status_code == 204
    assert client.put(loc, json={"EngineeringUnits": "kPa"}).status_code == 204
    j = client.get(loc).json()
    assert j["EngineeringUnits"] == "kPa" and j["Descriptor"] == "d"
    assert client.delete(loc).status_code == 204
    r = client.get(loc)
    assert r.status_code == 404 and r.json()["Errors"]


def test_create_duplicate_point_409(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    r = client.post(f"/piwebapi/dataservers/{ds['WebId']}/points", json={"Name": "SINUSOID"})
    assert r.status_code == 409


def test_create_point_bad_type_400(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    r = client.post(f"/piwebapi/dataservers/{ds['WebId']}/points", json={"Name": "x", "PointType": "Banana"})
    assert r.status_code == 400 and r.json()["Errors"]


def test_rename_point_keeps_webid(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    loc = client.post(f"/piwebapi/dataservers/{ds['WebId']}/points", json={"Name": "old"}).headers["location"]
    assert client.patch(loc, json={"Name": "renamed"}).status_code == 204
    assert client.get(loc).json()["Path"] == "\\\\PISRV01\\renamed"


def test_bad_webid_400(client):
    assert client.get("/piwebapi/points/garbage").status_code == 400


def test_wrong_kind_webid_400(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    assert client.get(f"/piwebapi/points/{ds['WebId']}").status_code == 400


def test_selected_fields(client):
    j = client.get("/piwebapi/dataservers", params={"selectedFields": "Items.Name"}).json()
    assert j == {"Items": [{"Name": "PISRV01"}]}


def test_selected_fields_nested(client):
    j = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid",
                                               "selectedFields": "name;links.value"}).json()
    assert set(j) == {"Name", "Links"} and set(j["Links"]) == {"Value"}


def test_points_multiple(client):
    j = client.get("/piwebapi/points/multiple",
                   params=[("path", "\\\\PISRV01\\sinusoid"), ("path", "\\\\PISRV01\\missing")]).json()
    assert j["Items"][0]["Identifier"] == "\\\\PISRV01\\sinusoid" and j["Items"][0]["IdentifierType"] == "Path"
    assert j["Items"][0]["Object"]["Name"] == "sinusoid" and j["Items"][0]["Exception"] is None
    assert j["Items"][1]["Object"] is None and j["Items"][1]["Exception"]["Errors"]


def test_points_multiple_by_webid(client):
    w = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\cdt158"}).json()["WebId"]
    j = client.get("/piwebapi/points/multiple", params={"webId": w}).json()
    assert j["Items"][0]["IdentifierType"] == "WebID" and j["Items"][0]["Object"]["Name"] == "cdt158"


def test_path_only_webid_type(client):
    p = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid", "webIdType": "PathOnly"}).json()
    assert p["WebId"].startswith("P1DP") and p["WebId"] in p["Links"]["Value"]
    assert client.get(f"/piwebapi/points/{p['WebId']}").json()["Name"] == "sinusoid"


def test_client_built_path_only_webid(client):
    w = make_path_webid("point", "\\\\pisrv01\\Sinusoid")
    assert client.get(f"/piwebapi/points/{w}").json()["Name"] == "sinusoid"


def test_reader_cannot_create_point(anon_client):
    ds = anon_client.get("/piwebapi/dataservers", auth=("reader", "reader")).json()["Items"][0]
    r = anon_client.post(f"/piwebapi/dataservers/{ds['WebId']}/points", json={"Name": "z"}, auth=("reader", "reader"))
    assert r.status_code == 403


def test_selected_fields_keeps_401_challenges(anon_client):
    r = anon_client.get("/piwebapi/dataservers", params={"selectedFields": "Items.Name"})
    assert r.status_code == 401 and len(r.headers.get_list("www-authenticate")) == 3
