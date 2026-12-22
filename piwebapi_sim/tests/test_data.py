import time
from datetime import datetime, timedelta, timezone

import pytest

from piwebapi_sim.data import (current_value, end_value, interpolated, plot, recorded, summary,
                               write_values)
from piwebapi_sim.generators import generate, sample_times

UTC = timezone.utc
T0 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
T9 = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)


@pytest.fixture
def sinusoid(store):
    return store.get_by_path("\\\\PISRV01\\sinusoid")


@pytest.fixture
def step1(store):
    return store.get_by_path("\\\\PISRV01\\step1")


def test_generator_deterministic():
    g = {"type": "random_walk", "base": 60, "amplitude": 10, "period": 600}
    assert generate(g, T0, "cdt158") == generate(g, T0, "cdt158")
    assert generate(g, T0, "cdt158") != generate(g, T0, "other")
    assert 50 <= generate(g, T0 + timedelta(seconds=123), "cdt158") <= 70


def test_generator_shapes():
    assert generate({"type": "sine", "amplitude": 50, "offset": 50, "period": 86400},
                    datetime(1970, 1, 1, 6, tzinfo=UTC), "x") == pytest.approx(100)
    assert generate({"type": "ramp", "min": 0, "max": 100, "period": 3600},
                    datetime(1970, 1, 1, 0, 30, tzinfo=UTC), "x") == pytest.approx(50)
    assert generate({"type": "step", "values": [0, 25, 50], "period": 900},
                    datetime(1970, 1, 1, 0, 16, tzinfo=UTC), "x") == 25
    assert generate({"type": "digital", "states": ["Off", "On"], "period": 1800},
                    datetime(1970, 1, 1, 0, 31, tzinfo=UTC), "x") == 1


def test_sample_times_aligned_and_limited():
    ts = sample_times(T0 - timedelta(seconds=150), T0, 60, 1000)
    assert ts == [T0 - timedelta(seconds=120), T0 - timedelta(seconds=60), T0]
    assert sample_times(T0 - timedelta(days=1), T0, 60, 2) == [T0 - timedelta(days=1), T0 - timedelta(days=1, seconds=-60)]
    assert sample_times(T0 - timedelta(days=1), T0, 60, 2, from_end=True) == [T0 - timedelta(seconds=60), T0]


def test_recorded_inside_range(store, sinusoid):
    vals = recorded(store, sinusoid, T0 - timedelta(hours=1), T0, now=T0)
    assert len(vals) == 61 and vals[0].ts < vals[-1].ts


def test_recorded_clipped_to_now(store, sinusoid):
    vals = recorded(store, sinusoid, T0 - timedelta(hours=1), T0 + timedelta(hours=1), now=T0)
    assert vals[-1].ts == T0


def test_recorded_reversed_range_is_descending(store, sinusoid):      # Review Focus 2
    vals = recorded(store, sinusoid, T0, T0 - timedelta(hours=1), now=T0)
    assert len(vals) == 61 and vals[0].ts > vals[-1].ts


def test_recorded_reversed_with_limit_takes_latest(store, sinusoid):
    vals = recorded(store, sinusoid, T0, T0 - timedelta(days=10), max_count=3, now=T0)
    assert [v.ts for v in vals] == [T0, T0 - timedelta(minutes=1), T0 - timedelta(minutes=2)]


def test_recorded_huge_range_capped(store):                             # Review Focus 3
    ds = store.get_by_path("\\\\PISRV01")
    p = store.create("point", "fast", ds.id, {"point_type": "Float32", "interval_s": 1,
                                              "generator": {"type": "sine", "amplitude": 1, "offset": 0, "period": 60}})
    t = time.perf_counter()
    vals = recorded(store, p, T0 - timedelta(days=3650), T0, max_count=1000, now=T0)
    assert len(vals) == 1000 and time.perf_counter() - t < 1.0


def test_stored_value_overrides_and_remove(store, sinusoid):
    write_values(store, sinusoid, [{"Timestamp": "2026-12-18T09:00:00Z", "Value": 123.0}])
    assert [v.value for v in recorded(store, sinusoid, T9, T9, now=T0)] == [123.0]
    write_values(store, sinusoid, [{"Timestamp": "2026-12-18T09:00:00Z", "Value": 0}], "Remove")
    assert recorded(store, sinusoid, T9, T9, now=T0) == []


def test_write_errors_per_item(store, sinusoid):
    errs = write_values(store, sinusoid, [{"Timestamp": "*", "Value": 1}, {"Timestamp": "bad", "Value": 2},
                                          {"Value": "abc"}, {"Timestamp": "*"}])
    assert errs[0] is None and errs[1] and errs[2] and errs[3]


def test_write_without_timestamp_is_now(store, sinusoid):
    write_values(store, sinusoid, [{"Value": 42.5}])
    assert current_value(store, sinusoid).value == 42.5


def test_future_value_end_value(store, sinusoid):
    write_values(store, sinusoid, [{"Timestamp": "2030-01-01T00:00:00Z", "Value": 7}])
    assert end_value(store, sinusoid).value == 7.0
    assert current_value(store, sinusoid).value != 7.0


def test_digital_values(store):
    p = store.get_by_path("\\\\PISRV01\\pump_status")
    v = current_value(store, p, now=T0).value
    assert set(v) == {"Name", "Value", "IsSystem"} and v["Name"] in ("Off", "On")
    errs = write_values(store, p, [{"Timestamp": "2026-12-18T09:00:00Z", "Value": "on"},
                                   {"Timestamp": "2026-12-18T09:01:00Z", "Value": 0},
                                   {"Timestamp": "2026-12-18T09:02:00Z", "Value": {"Name": "Off", "Value": 0}},
                                   {"Timestamp": "2026-12-18T09:03:00Z", "Value": "Broken"}])
    assert errs[:3] == [None, None, None] and errs[3]
    v = recorded(store, p, T9, T9, now=T0)[0].value
    assert v == {"Name": "On", "Value": 1, "IsSystem": False}


def test_digital_bad_state_errors(store):
    p = store.get_by_path("\\\\PISRV01\\pump_status")
    assert write_values(store, p, [{"Timestamp": "*", "Value": "Broken"}])[0]


def test_int_and_string_coercion(store):
    s = store.get_by_path("\\\\PISRV01\\step1")
    b = store.get_by_path("\\\\PISRV01\\batch_id")
    assert write_values(store, s, [{"Timestamp": "2026-12-18T09:00:00Z", "Value": 3.0}]) == [None]
    assert recorded(store, s, T9, T9, now=T0)[0].value == 3
    assert write_values(store, b, [{"Timestamp": "2026-12-18T09:00:00Z", "Value": 12}]) == [None]
    assert recorded(store, b, T9, T9, now=T0)[0].value == "12"


def test_interpolated_linear(store, sinusoid):
    write_values(store, sinusoid, [{"Timestamp": "2026-12-18T09:00:00Z", "Value": 0},
                                   {"Timestamp": "2026-12-18T09:01:00Z", "Value": 60}])
    vals = interpolated(store, sinusoid, T9, T9 + timedelta(minutes=1), timedelta(seconds=30), now=T0)
    assert [v.value for v in vals] == [0, 30, 60]


def test_interpolated_step_for_digital(store):
    p = store.get_by_path("\\\\PISRV01\\pump_status")
    vals = interpolated(store, p, T0 - timedelta(hours=1), T0, timedelta(minutes=10), now=T0)
    assert len(vals) == 7 and all(isinstance(v.value, dict) for v in vals)


def test_plot_buckets(store, sinusoid):
    vals = plot(store, sinusoid, T0 - timedelta(hours=4), T0, 4, now=T0)
    assert 4 <= len(vals) <= 16 and [v.ts for v in vals] == sorted(v.ts for v in vals)


def test_summary_average(store, step1):
    s = {i["Type"]: i["Value"].value for i in summary(store, step1, T0 - timedelta(days=1), T0,
                                                       ["Average", "Count", "Minimum", "Maximum", "Range"], now=T0)}
    assert s["Count"] == 289 and 0 <= s["Average"] <= 100
    assert s["Minimum"] == 0 and s["Maximum"] == 100 and s["Range"] == 100
