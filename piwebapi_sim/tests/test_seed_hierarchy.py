"""The demo AF hierarchy in seed.yaml: three areas, each with a pump and two other pieces of equipment."""
DB = "\\\\AFSRV01\\Plant"

EXPECTED = {
    "Area1": ["Pump01", "Tank01", "Valve01"],
    "Area2": ["Compressor02", "HeatExchanger02", "Pump02"],
    "Area3": ["Boiler03", "FlowMeter03", "Pump03"],
}


def _names(client, url):
    return [i["Name"] for i in client.get(url).json()["Items"]]


def test_areas_and_equipment(client):
    db = client.get("/piwebapi/assetdatabases", params={"path": DB}).json()
    areas = client.get(db["Links"]["Elements"]).json()["Items"]
    assert [a["Name"] for a in areas] == list(EXPECTED)
    for area in areas:
        assert _names(client, area["Links"]["Elements"]) == EXPECTED[area["Name"]]


def test_every_pi_point_attribute_resolves(client):
    """Each PI Point attribute (including %Element% ConfigStrings) points at an existing tag with data."""
    checked = 0
    for area, equipment in EXPECTED.items():
        for eq in equipment:
            el = client.get("/piwebapi/elements", params={"path": f"{DB}\\{area}\\{eq}"}).json()
            attrs = client.get(el["Links"]["Attributes"], params={"searchFullHierarchy": True}).json()["Items"]
            assert len(attrs) >= 3, eq
            for a in attrs:
                if a["DataReferencePlugIn"] == "PI Point":
                    assert client.get(a["Links"]["Point"]).status_code == 200, a["Path"]
                    v = client.get(a["Links"]["Value"]).json()
                    assert v["Good"] is True, a["Path"]
                    checked += 1
    assert checked >= 20


def test_element_config_string_maps_to_tag(client):
    a = client.get("/piwebapi/attributes", params={"path": f"{DB}\\Area2\\Compressor02|DischargePressure"}).json()
    assert a["ConfigString"] == "\\\\%Server%\\%Element%.DischargePressure"
    assert client.get(a["Links"]["Point"]).json()["Path"] == "\\\\PISRV01\\Compressor02.DischargePressure"


def test_broken_seed_leaves_store_empty(settings, tmp_path):
    """Seed loading is one transaction: a bad entry halfway must not leave a half-loaded database
    (which would never be reloaded, because seeding only runs on an empty store)."""
    import pytest
    from piwebapi_sim.db import Store
    from piwebapi_sim.seed import load_seed
    bad = tmp_path / "bad.yaml"
    bad.write_text("points:\n  - {name: ok1}\n  - {name: ok1}\n", encoding="utf-8")  # duplicate tag
    s = Store(str(tmp_path / "x.db"))
    with pytest.raises(ValueError):
        load_seed(s, bad, settings)
    assert s.is_empty()
    s.close()
