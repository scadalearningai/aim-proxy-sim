from cryptography import x509

from piwebapi_sim.__main__ import main
from piwebapi_sim.certs import generate_self_signed
from tests.conftest import make_client


def test_values_and_webids_survive_restart(settings):
    with make_client(settings, ("admin", "admin")) as c1:
        w = c1.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid"}).json()["WebId"]
        c1.post(f"/piwebapi/streams/{w}/value", json={"Timestamp": "2030-01-01T00:00:00Z", "Value": 9})
        c1.app.state.store.close()
    with make_client(settings, ("admin", "admin")) as c2:
        assert c2.get(f"/piwebapi/streams/{w}/end").json()["Value"] == 9


def test_reset_restores_seed(client):
    ds = client.get("/piwebapi/dataservers").json()["Items"][0]
    client.post(f"/piwebapi/dataservers/{ds['WebId']}/points", json={"Name": "tmp1"})
    assert client.post("/piwebapi/simulator/reset").status_code == 204
    assert client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\tmp1"}).status_code == 404
    assert client.get("/piwebapi/points", params={"path": "\\\\PISRV01\\sinusoid"}).status_code == 200


def test_gen_cert(tmp_path):
    generate_self_signed(tmp_path / "c.pem", tmp_path / "k.pem", ["localhost", "127.0.0.1"])
    pem = (tmp_path / "c.pem").read_bytes()
    assert pem.startswith(b"-----BEGIN CERTIFICATE-----")
    san = x509.load_pem_x509_certificate(pem).extensions.get_extension_for_class(x509.SubjectAlternativeName)
    assert "localhost" in san.value.get_values_for_type(x509.DNSName)
    assert (tmp_path / "k.pem").read_bytes().startswith(b"-----BEGIN")


def test_main_runs_uvicorn_with_options(tmp_path):
    calls = {}
    cfg = tmp_path / "config.yaml"
    cfg.write_text(f"db_path: '{(tmp_path / 'x.db').as_posix()}'\nseed_path: none.yaml\n", encoding="utf-8")
    main(["--port", "9999", "--host", "127.0.0.1", "--config", str(cfg)],
         run=lambda app, **kw: calls.update(app=app, **kw))
    assert calls["port"] == 9999 and calls["host"] == "127.0.0.1" and "ssl_certfile" not in calls
    assert calls["app"].state.settings.db_path.endswith("x.db")


def test_main_gen_cert_enables_https(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = {}
    main(["--gen-cert", "--config", "missing.yaml"], run=lambda app, **kw: calls.update(kw))
    assert calls["ssl_certfile"].endswith("cert.pem") and (tmp_path / "data" / "cert.pem").exists()
    assert calls["port"] == 8443
