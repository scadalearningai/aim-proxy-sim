import json

from tests.conftest import make_client


def test_batch_chain(client):
    body = {
        "1": {"Method": "GET", "Resource": "http://testserver/piwebapi/points?path=\\\\PISRV01\\sinusoid"},
        "2": {"Method": "GET", "Resource": "/piwebapi/streams/{0}/value", "ParentIds": ["1"],
              "Parameters": ["$.1.Content.WebId"]},
    }
    r = client.post("/piwebapi/batch", json=body)
    assert r.status_code == 207
    j = r.json()
    assert j["1"]["Status"] == 200 and j["2"]["Status"] == 200 and "Value" in j["2"]["Content"]


def test_batch_items_index_parameter(client):
    body = {
        "ds": {"Method": "GET", "Resource": "/piwebapi/dataservers"},
        "pts": {"Method": "GET", "Resource": "/piwebapi/dataservers/{0}/points?maxCount=2", "ParentIds": ["ds"],
                "Parameters": ["$.ds.Content.Items[0].WebId"]},
    }
    j = client.post("/piwebapi/batch", json=body).json()
    assert len(j["pts"]["Content"]["Items"]) == 2


def test_batch_write_with_string_content(client):
    w = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid"}).json()["WebId"]
    body = {"w": {"Method": "POST", "Resource": f"/piwebapi/streams/{w}/value",
                  "Content": json.dumps({"Timestamp": "2030-01-01T00:00:00Z", "Value": 5})},
            "r": {"Method": "GET", "Resource": f"/piwebapi/streams/{w}/end", "ParentIds": ["w"]}}
    j = client.post("/piwebapi/batch", json=body).json()
    assert j["w"]["Status"] == 202 and j["r"]["Content"]["Value"] == 5


def test_batch_parent_failure(client):
    body = {"a": {"Method": "GET", "Resource": "/piwebapi/points/garbage"},
            "b": {"Method": "GET", "Resource": "/piwebapi/streams/{0}/value", "ParentIds": ["a"],
                  "Parameters": ["$.a.Content.WebId"]}}
    j = client.post("/piwebapi/batch", json=body).json()
    assert j["a"]["Status"] == 400 and j["b"]["Status"] == 409 and j["b"]["Content"]["Errors"]


def test_batch_unknown_parent_and_cycle(client):
    body = {"x": {"Method": "GET", "Resource": "/piwebapi", "ParentIds": ["missing"]},
            "c1": {"Method": "GET", "Resource": "/piwebapi", "ParentIds": ["c2"]},
            "c2": {"Method": "GET", "Resource": "/piwebapi", "ParentIds": ["c1"]},
            "ok": {"Method": "GET", "Resource": "/piwebapi"}}
    j = client.post("/piwebapi/batch", json=body).json()
    assert j["x"]["Status"] == 400 and j["c1"]["Status"] == 400 and j["c2"]["Status"] == 400
    assert j["ok"]["Status"] == 200


def test_batch_bad_parameter_path(client):
    body = {"a": {"Method": "GET", "Resource": "/piwebapi"},
            "b": {"Method": "GET", "Resource": "/piwebapi/points/{0}", "ParentIds": ["a"],
                  "Parameters": ["$.a.Content.Nope"]}}
    assert client.post("/piwebapi/batch", json=body).json()["b"]["Status"] == 400


def test_batch_request_template_unsupported(client):
    body = {"t": {"Method": "GET", "RequestTemplate": {"Resource": "/piwebapi"}}}
    assert client.post("/piwebapi/batch", json=body).json()["t"]["Status"] == 400


def test_batch_body_must_be_object(client):
    assert client.post("/piwebapi/batch", json=[1, 2]).status_code == 400


def test_batch_reader_can_read_but_not_write(settings):
    with make_client(settings, ("reader", "reader")) as c:
        body = {"r": {"Method": "GET", "Resource": "/piwebapi/dataservers"},
                "w": {"Method": "POST", "Resource": "/piwebapi/simulator/reset"}}
        r = c.post("/piwebapi/batch", json=body)
        assert r.status_code == 207
        assert r.json()["r"]["Status"] == 200 and r.json()["w"]["Status"] == 403


def test_batch_requires_auth(anon_client):
    assert anon_client.post("/piwebapi/batch", json={}).status_code == 401
