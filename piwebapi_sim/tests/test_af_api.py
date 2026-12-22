from piwebapi_sim.webid import make_path_webid

PUMP = "\\\\AFSRV01\\Plant\\Area1\\Pump01"


def _attr(client, path):
    return client.get("/piwebapi/attributes", params={"path": path}).json()


def test_navigate_to_attribute(client):
    srv = client.get("/piwebapi/assetservers").json()["Items"][0]
    assert srv["Name"] == "AFSRV01" and srv["WebId"].startswith("F1RS") and srv["ServerVersion"] == "2.10.9.593"
    db = client.get(srv["Links"]["Databases"]).json()["Items"][0]
    assert db["Path"] == "\\\\AFSRV01\\Plant" and db["WebId"].startswith("F1RD")
    area = client.get(db["Links"]["Elements"]).json()["Items"][0]
    assert area["HasChildren"] is True and area["WebId"].startswith("F1Em")
    pump = client.get(area["Links"]["Elements"]).json()["Items"][0]
    names = [a["Name"] for a in client.get(pump["Links"]["Attributes"]).json()["Items"]]
    assert names == ["Flow", "Manufacturer", "RatedPower", "Speed", "Status"]


def test_lookup_by_path(client):
    assert client.get("/piwebapi/assetservers", params={"path": "\\\\afsrv01"}).json()["Name"] == "AFSRV01"
    assert client.get("/piwebapi/assetdatabases", params={"path": "\\\\AFSRV01\\Plant"}).json()["Name"] == "Plant"
    assert client.get("/piwebapi/elements", params={"path": PUMP}).json()["Name"] == "Pump01"
    assert client.get("/piwebapi/elements", params={"path": PUMP + "x"}).status_code == 404


def test_attribute_by_path_and_pi_point_value(client):
    a = _attr(client, PUMP + "|Flow")
    assert a["DataReferencePlugIn"] == "PI Point" and a["WebId"].startswith("F1AbE")
    assert a["ConfigString"] == "\\\\PISRV01\\ramp1" and a["IsConfigurationItem"] is False
    assert client.put(a["Links"]["Value"], json={"Value": 55.5}).status_code == 204
    p = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\ramp1"}).json()
    assert client.get(p["Links"]["Value"]).json()["Value"] == 55.5
    assert client.get(a["Links"]["Point"]).json()["Name"] == "ramp1"


def test_attribute_streams_use_point(client):
    a = _attr(client, PUMP + "|Flow")
    j = client.get(a["Links"]["RecordedData"], params={"startTime": "*-1h"}).json()
    assert len(j["Items"]) >= 60 and j["UnitsAbbreviation"] == "m3/h"


def test_static_attribute_put_get(client):
    a = _attr(client, PUMP + "|Manufacturer")
    assert a["IsConfigurationItem"] is True and "Point" not in a["Links"]
    assert client.put(a["Links"]["Value"], json={"Value": "KSB"}).status_code == 204
    assert client.get(a["Links"]["Value"]).json()["Value"] == "KSB"
    assert client.get(f"/piwebapi/streams/{a['WebId']}/value").json()["Value"] == "KSB"
    assert len(client.get(f"/piwebapi/streams/{a['WebId']}/recorded").json()["Items"]) == 1


def test_static_attribute_type_coercion(client):
    a = _attr(client, PUMP + "|RatedPower")
    assert client.put(a["Links"]["Value"], json={"Value": "abc"}).status_code == 400
    client.put(a["Links"]["Value"], json={"Value": "90"})
    v = client.get(a["Links"]["Value"]).json()
    assert v["Value"] == 90.0 and v["UnitsAbbreviation"] == "kW"


def test_nested_attribute(client):
    flow = _attr(client, PUMP + "|Flow")
    assert flow["HasChildren"] is True
    kids = client.get(flow["Links"]["Attributes"]).json()["Items"]
    assert [k["Path"] for k in kids] == [PUMP + "|Flow|Setpoint"]
    sp = _attr(client, "\\\\afsrv01\\plant\\area1\\pump01|flow|setpoint")
    assert sp["Links"]["Parent"] == flow["Links"]["Self"]
    assert client.get(sp["Links"]["Value"]).json()["Value"] == 50


def test_create_child_attribute(client):
    flow = _attr(client, PUMP + "|Flow")
    r = client.post(flow["Links"]["Attributes"], json={"Name": "HighLimit", "Type": "Double", "Value": 95})
    assert r.status_code == 201
    assert _attr(client, PUMP + "|Flow|HighLimit")["Name"] == "HighLimit"


def test_full_hierarchy_attributes(client):
    pump = client.get("/piwebapi/elements", params={"path": PUMP}).json()
    direct = [a["Name"] for a in client.get(pump["Links"]["Attributes"]).json()["Items"]]
    full = [a["Name"] for a in client.get(pump["Links"]["Attributes"], params={"searchFullHierarchy": "true"}).json()["Items"]]
    assert "Setpoint" not in direct and "Setpoint" in full


def test_config_string_substitution_and_readonly(client):
    sp = _attr(client, PUMP + "|Speed")
    assert sp["ConfigString"] == "\\\\%Server%\\%Element%.Speed;ReadOnly=True"
    assert "Pump01.Speed" in client.get(sp["Links"]["Point"]).json()["Path"]
    assert client.get(sp["Links"]["Value"]).json()["UnitsAbbreviation"] == "rpm"
    r = client.put(sp["Links"]["Value"], json={"Value": 1})
    assert r.status_code == 400 and "read-only" in r.json()["Errors"][0]
    r = client.post(f"/piwebapi/streams/{sp['WebId']}/value", json={"Value": 1})
    assert r.status_code == 400


def test_dangling_pi_point_reference(client):
    pump = client.get("/piwebapi/elements", params={"path": PUMP}).json()
    r = client.post(pump["Links"]["Attributes"],
                    json={"Name": "Ghost", "DataReferencePlugIn": "PI Point", "ConfigString": "nope_tag"})
    assert r.status_code == 201
    a = client.get(r.headers["location"]).json()
    assert "Point" not in a["Links"]
    r = client.get(a["Links"]["Value"])
    assert r.status_code == 404 and "PI Point not found" in r.json()["Errors"][0]


def test_bad_config_string_400(client):
    pump = client.get("/piwebapi/elements", params={"path": PUMP}).json()
    r = client.post(pump["Links"]["Attributes"],
                    json={"Name": "Bad", "DataReferencePlugIn": "PI Point", "ConfigString": "%Nope%"})
    assert r.status_code == 400


def test_bad_data_reference_400(client):
    pump = client.get("/piwebapi/elements", params={"path": PUMP}).json()
    r = client.post(pump["Links"]["Attributes"], json={"Name": "X", "DataReferencePlugIn": "Formula"})
    assert r.status_code == 400


def test_attributes_multiple(client):
    j = client.get("/piwebapi/attributes/multiple",
                   params=[("path", PUMP + "|Flow"), ("path", PUMP + "|Flow|Setpoint")]).json()
    assert [i["Object"]["Name"] for i in j["Items"]] == ["Flow", "Setpoint"]


def test_elements_multiple(client):
    j = client.get("/piwebapi/elements/multiple",
                   params=[("path", PUMP), ("path", "\\\\AFSRV01\\Plant\\Nope")]).json()
    assert j["Items"][0]["Object"]["Name"] == "Pump01" and j["Items"][1]["Exception"]


def test_attribute_path_only_webid(client):
    w = make_path_webid("attribute", PUMP + "|Flow")
    assert client.get(f"/piwebapi/streams/{w}/value").status_code == 200
    assert client.get(f"/piwebapi/attributes/{w}").json()["Name"] == "Flow"


def test_create_and_delete_element(client):
    area = client.get("/piwebapi/elements", params={"path": "\\\\AFSRV01\\Plant\\Area1"}).json()
    r = client.post(area["Links"]["Elements"], json={"Name": "Pump02", "Description": "spare"})
    assert r.status_code == 201
    el = client.get(r.headers["location"]).json()
    assert el["Path"] == "\\\\AFSRV01\\Plant\\Area1\\Pump02" and el["Description"] == "spare"
    r = client.post(el["Links"]["Attributes"], json={"Name": "Speed", "Type": "Double", "Value": 1450})
    assert r.status_code == 201
    attr_loc = r.headers["location"]
    assert client.get(client.get(attr_loc).json()["Links"]["Value"]).json()["Value"] == 1450
    assert client.delete(el["Links"]["Self"]).status_code == 204
    assert client.get(attr_loc).status_code == 404


def test_create_root_element_in_database(client):
    db = client.get("/piwebapi/assetdatabases", params={"path": "\\\\AFSRV01\\Plant"}).json()
    r = client.post(db["Links"]["Elements"], json={"Name": "Area9"})
    assert r.status_code == 201
    assert client.post(db["Links"]["Elements"], json={"Name": "area9"}).status_code == 409


def test_patch_element_and_attribute(client):
    el = client.get("/piwebapi/elements", params={"path": "\\\\AFSRV01\\Plant\\Area1"}).json()
    assert client.patch(el["Links"]["Self"], json={"Description": "Area one"}).status_code == 204
    assert client.get(el["Links"]["Self"]).json()["Description"] == "Area one"
    a = _attr(client, PUMP + "|RatedPower")
    assert client.patch(a["Links"]["Self"], json={"DefaultUnitsName": "MW"}).status_code == 204
    assert client.get(a["Links"]["Self"]).json()["DefaultUnitsName"] == "MW"


def test_delete_attribute(client):
    a = _attr(client, PUMP + "|Manufacturer")
    assert client.delete(a["Links"]["Self"]).status_code == 204
    assert client.get("/piwebapi/attributes", params={"path": PUMP + "|Manufacturer"}).status_code == 404


def test_point_attributes(client):
    p = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid"}).json()
    items = {i["Name"]: i["Value"] for i in client.get(p["Links"]["Attributes"]).json()["Items"]}
    assert items["descriptor"] == "12 Hour Sine Wave" and items["engunits"] == "%" and items["pointtype"] == "Float32"
