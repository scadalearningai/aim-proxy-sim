import base64
from uuid import uuid4

import pytest

from piwebapi_sim.webid import WebIdInfo, make_path_webid, make_webid, parse_webid


def test_webid_roundtrip():
    u = uuid4()
    w = make_webid("point", u, "\\\\PISRV01\\sinusoid")
    assert w.startswith("F1DP")
    assert parse_webid(w) == WebIdInfo("point", u, "\\\\PISRV01\\SINUSOID")


@pytest.mark.parametrize("kind,prefix", [
    ("dataserver", "F1DS"), ("point", "F1DP"), ("assetserver", "F1RS"),
    ("assetdatabase", "F1RD"), ("element", "F1Em"), ("attribute", "F1AbE"),
])
def test_full_prefixes(kind, prefix):
    u = uuid4()
    w = make_webid(kind, u, "\\\\X\\Y")
    assert w.startswith(prefix) and parse_webid(w).kind == kind and parse_webid(w).uid == u


def test_path_only_webid():
    w = make_path_webid("point", "\\\\PISRV01\\sinusoid")
    assert w == "P1DP" + base64.urlsafe_b64encode(b"PISRV01\\SINUSOID").rstrip(b"=").decode()
    assert parse_webid(w) == WebIdInfo("point", None, "\\\\PISRV01\\SINUSOID")
    a = make_path_webid("attribute", "\\\\AFSRV01\\Plant\\Area1\\Pump01|Flow|Setpoint")
    assert a.startswith("P1AbE") and parse_webid(a).path.endswith("|FLOW|SETPOINT")


@pytest.mark.parametrize("bad", ["XXnotawebid", "", "F1DP", "F1DP!!!!", "P1ZZabc", "F1DPshort"])
def test_webid_bad(bad):
    with pytest.raises(ValueError):
        parse_webid(bad)
