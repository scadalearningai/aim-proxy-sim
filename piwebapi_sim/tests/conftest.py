from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from piwebapi_sim.app import create_app
from piwebapi_sim.config import load_settings

ROOT = Path(__file__).resolve().parents[1]


def make_client(settings, auth=None) -> TestClient:
    c = TestClient(create_app(settings))
    if auth:
        c.auth = auth
    return c


@pytest.fixture
def settings(tmp_path):
    s = load_settings(None)
    s.db_path = str(tmp_path / "sim.db")
    s.seed_path = str(ROOT / "seed.yaml")
    return s


@pytest.fixture
def client(settings):
    with make_client(settings, ("admin", "admin")) as c:
        yield c


@pytest.fixture
def anon_client(settings):
    with make_client(settings) as c:
        yield c


@pytest.fixture
def store(settings):
    from piwebapi_sim.db import Store
    from piwebapi_sim.seed import load_seed
    s = Store(settings.db_path)
    load_seed(s, settings.seed_path, settings)
    yield s
    s.close()


def _point_webid(client, name):
    return client.get("/piwebapi/points", params={"path": f"\\\\PISRV01\\{name}"}).json()["WebId"]


@pytest.fixture
def sin_webid(client):
    return _point_webid(client, "sinusoid")


@pytest.fixture
def ramp_webid(client):
    return _point_webid(client, "ramp1")


@pytest.fixture
def pump_webid(client):
    return _point_webid(client, "pump_status")
