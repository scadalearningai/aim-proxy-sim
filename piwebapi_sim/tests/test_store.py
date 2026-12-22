from datetime import datetime, timezone

import pytest

from piwebapi_sim.db import Store
from piwebapi_sim.seed import load_seed

UTC = timezone.utc


def test_seed_paths(store):
    assert store.get_by_path("\\\\pisrv01\\SINUSOID").kind == "point"
    assert store.get_by_path("\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow").props["config_string"] == "\\\\PISRV01\\ramp1"
    assert store.get_by_path("\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow|Setpoint").props["value"] == 50
    assert store.get_by_path("\\\\PISRV01\\Pump01.Speed").props["units"] == "rpm"


def test_point_ids_sequential(store):
    ds = store.get_by_path("\\\\PISRV01")
    ids = sorted(p.props["point_id"] for p in store.children(ds.id, "point"))
    assert ids == list(range(1, len(ids) + 1))


def test_webid_property(store):
    p = store.get_by_path("\\\\PISRV01\\sinusoid")
    assert p.webid.startswith("F1DP")


def test_rename_moves_children(store):
    el = store.get_by_path("\\\\AFSRV01\\Plant\\Area1")
    store.update(el.id, name="AreaX")
    assert store.get_by_path("\\\\AFSRV01\\Plant\\AreaX\\Pump01|Flow|Setpoint") is not None
    assert store.get_by_path("\\\\AFSRV01\\Plant\\Area1\\Pump01") is None


def test_update_merges_props(store):
    p = store.get_by_path("\\\\PISRV01\\sinusoid")
    p2 = store.update(p.id, description="d", props={"units": "bar"})
    assert p2.description == "d" and p2.props["units"] == "bar" and p2.props["point_type"] == "Float32"


def test_delete_cascades(store):
    el = store.get_by_path("\\\\AFSRV01\\Plant\\Area1")
    store.delete(el.id)
    assert store.get_by_path("\\\\AFSRV01\\Plant\\Area1\\Pump01") is None
    assert store.get_by_path("\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow|Setpoint") is None


def test_children_filter(store):
    ds = store.get_by_path("\\\\PISRV01")
    assert [o.name for o in store.children(ds.id, "point", "s*")] == ["sinusoid", "step1"]
    assert [o.name for o in store.children(ds.id, "point", "S?EP1")] == ["step1"]
    assert len(store.children(ds.id, "point", "*", start_index=1, max_count=2)) == 2


def test_duplicate_create_rejected(store):
    ds = store.get_by_path("\\\\PISRV01")
    with pytest.raises(ValueError):
        store.create("point", "SINUSOID", ds.id, {})


def test_values_modes(store):
    p = store.get_by_path("\\\\PISRV01\\sinusoid")
    t = datetime(2026, 1, 1, tzinfo=UTC)
    store.put_value(p.id, t, 1.0, {}, "Replace")
    store.put_value(p.id, t, 2.0, {}, "NoReplace")
    assert [v.value for v in store.stored_values(p.id, t, t)] == [1.0]
    store.put_value(p.id, t, 3.0, {}, "Replace")
    assert store.stored_values(p.id, t, t)[0].value == 3.0
    store.put_value(p.id, t, None, {}, "Remove")
    assert store.stored_values(p.id, t, t)[0].removed is True
    assert store.delete_values(p.id, t, t) == 1


def test_reset_and_persistence(settings):
    s = Store(settings.db_path)
    load_seed(s, settings.seed_path, settings)
    ds = s.get_by_path("\\\\PISRV01")
    s.create("point", "extra", ds.id, {})
    s.close()
    s2 = Store(settings.db_path)
    assert s2.get_by_path("\\\\PISRV01\\extra") is not None
    s2.reset()
    assert s2.is_empty()
    s2.close()


def test_app_opens_and_seeds_store(client):
    assert client.app.state.store.get_by_path("\\\\PISRV01\\sinusoid") is not None


def test_reset_endpoint_restores_seed(client):
    st = client.app.state.store
    ds = st.get_by_path("\\\\PISRV01")
    st.create("point", "tmp1", ds.id, {})
    assert client.post("/piwebapi/simulator/reset").status_code == 204
    assert st.get_by_path("\\\\PISRV01\\tmp1") is None and st.get_by_path("\\\\PISRV01\\sinusoid") is not None
