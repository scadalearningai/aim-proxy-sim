import pytest

from piwebapi_sim.configstring import resolve_config_string

PUMP = "\\\\AFSRV01\\Plant\\Area1\\Pump01"


def _attr(store, name):
    return store.get_by_path(f"{PUMP}|{name}")


def test_substitution_and_options(store, settings):
    a = _attr(store, "Speed")
    assert resolve_config_string(a.props["config_string"], a, store, settings) == \
        ("\\\\PISRV01\\Pump01.Speed", {"ReadOnly": "True"})


def test_point_id_suffix_and_default_server(store, settings):
    a = _attr(store, "Flow")
    assert resolve_config_string("ramp1?12", a, store, settings) == ("\\\\PISRV01\\ramp1", {})


def test_parent_element_and_attribute(store, settings):
    a = _attr(store, "Flow")
    assert resolve_config_string("%..\\Element%_%Attribute%", a, store, settings) == ("\\\\PISRV01\\Area1_Flow", {})


def test_parent_attribute_and_database(store, settings):
    a = store.get_by_path(f"{PUMP}|Flow|Setpoint")
    assert resolve_config_string("%Database%.%..|Attribute%.%Attribute%", a, store, settings) == \
        ("\\\\PISRV01\\Plant.Flow.Setpoint", {})


def test_multiple_options(store, settings):
    a = _attr(store, "Flow")
    assert resolve_config_string("\\\\PISRV01\\ramp1;ReadOnly=False;UOM=m3/h", a, store, settings) == \
        ("\\\\PISRV01\\ramp1", {"ReadOnly": "False", "UOM": "m3/h"})


@pytest.mark.parametrize("cfg", ["%Bogus%", "", "%..|Attribute%"])
def test_invalid(store, settings, cfg):
    with pytest.raises(ValueError):
        resolve_config_string(cfg, _attr(store, "Flow"), store, settings)
