def test_root_links(client):
    r = client.get("/piwebapi")
    assert r.status_code == 200
    assert r.json()["Links"]["DataServers"].endswith("/piwebapi/dataservers")


def test_system_product(client):
    j = client.get("/piwebapi/system").json()
    assert j["ProductTitle"] == "PI Web API 2023 SP1 (Simulator)"
    assert j["ProductVersion"] == "1.19.0.0"


def test_system_versions(client):
    j = client.get("/piwebapi/system/versions").json()
    assert j["PI Web API"]["FullVersion"] == "1.19.0.0"


def test_unknown_route_uses_pi_error_format(client):
    r = client.get("/piwebapi/nope")
    assert r.status_code == 404 and "Errors" in r.json()
