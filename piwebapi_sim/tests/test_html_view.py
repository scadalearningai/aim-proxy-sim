"""Browser view: JSON responses rendered as HTML with clickable links, like the real PI Web API."""
BROWSER = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


def test_browser_gets_html_with_clickable_links(client):
    r = client.get("/piwebapi", headers=BROWSER)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert '<a href="http://testserver/piwebapi/dataservers">http://testserver/piwebapi/dataservers</a>' in r.text


def test_programmatic_clients_still_get_json(client):
    assert client.get("/piwebapi").headers["content-type"].startswith("application/json")
    r = client.get("/piwebapi", headers={"Accept": "application/json"})
    assert r.json()["Links"]["DataServers"].endswith("/piwebapi/dataservers")


def test_html_follows_links_end_to_end(client):
    root = client.get("/piwebapi").json()
    ds_list = client.get(root["Links"]["DataServers"], headers=BROWSER)
    ds_link = client.get(root["Links"]["DataServers"]).json()["Items"][0]["Links"]["Points"]
    assert f'<a href="{ds_link}">' in ds_list.text


def test_html_escapes_values(client, ramp_webid):
    client.patch(f"/piwebapi/points/{ramp_webid}", json={"Descriptor": "<script>alert(1)</script>"})
    r = client.get(f"/piwebapi/points/{ramp_webid}", headers=BROWSER)
    assert "<script>alert" not in r.text and "&lt;script&gt;alert(1)&lt;/script&gt;" in r.text



def test_errors_render_as_html_with_status(client):
    r = client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\nope"}, headers=BROWSER)
    assert r.status_code == 404 and r.headers["content-type"].startswith("text/html") and "Errors" in r.text


def test_unauthorized_html_keeps_challenges(anon_client):
    r = anon_client.get("/piwebapi", headers=BROWSER)
    assert r.status_code == 401 and r.headers["content-type"].startswith("text/html")
    schemes = [v.split()[0] for v in r.headers.get_list("www-authenticate")]
    assert set(schemes) == {"Basic", "Negotiate", "Bearer"}


def test_selected_fields_applies_in_html(client):
    r = client.get("/piwebapi/dataservers", params={"selectedFields": "Items.Name"}, headers=BROWSER)
    assert "PISRV01" in r.text and "ServerVersion" not in r.text


def test_every_link_opens_a_page(client):
    """Crawl every link reachable from /piwebapi: each must answer 200, like the real PI Web API."""
    def collect(v, out):
        if isinstance(v, str) and v.startswith("http"):
            out.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                collect(x, out)
        elif isinstance(v, list):
            for x in v:
                collect(x, out)
    seen, bad, queue = set(), [], ["http://testserver/piwebapi"]
    while queue:
        url = queue.pop()
        if url in seen:
            continue
        seen.add(url)
        r = client.get(url)
        if r.status_code != 200:
            bad.append(f"{r.status_code} {url}")
            continue
        found = []
        collect(r.json(), found)
        queue.extend(u for u in found if u not in seen)
    assert len(seen) > 100 and bad == []


def test_static_attribute_summary(client):
    a = client.get("/piwebapi/attributes", params={"path": "\\\\AFSRV01\\Plant\\Area1\\Pump01|RatedPower"}).json()
    r = client.get(a["Links"]["SummaryData"], params={"startTime": "*-2d", "endTime": "*",
                                                      "summaryType": "Average,Total,Count,Range"})
    got = {i["Type"]: i["Value"]["Value"] for i in r.json()["Items"]}
    assert r.status_code == 200 and got["Average"] == 75.0 and got["Range"] == 0.0 and got["Count"] == 1
    assert abs(got["Total"] - 150.0) < 1e-6
    text = client.get("/piwebapi/attributes", params={"path": "\\\\AFSRV01\\Plant\\Area1\\Pump01|Manufacturer"}).json()
    j = client.get(text["Links"]["SummaryData"], params={"summaryType": "Average"}).json()
    assert j["Items"][0]["Value"]["Good"] is False


def test_post_and_docs_are_not_wrapped(client, ramp_webid):
    r = client.post(f"/piwebapi/streams/{ramp_webid}/value", json={"Value": 1.0},
                    headers={**BROWSER, "Content-Type": "application/json"})
    assert r.status_code == 202 and not r.headers.get("content-type", "").startswith("text/html")
    assert client.get("/openapi.json", headers=BROWSER).headers["content-type"].startswith("application/json")
