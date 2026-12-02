import datetime as dt

import pytest
from lasrc_ancillary.providers.gdas.cycles import (
    GdasFile,
    cycle_weights,
    gdas_cycles,
    gdas_files,
    mode_of,
)


def iso(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def utc(hour: int) -> dt.datetime:
    return dt.datetime(2026, 3, 14, tzinfo=dt.UTC) + dt.timedelta(hours=hour)


def test_mid_cycle():
    assert gdas_cycles(iso("2026-03-14T15:12:34Z")) == (
        iso("2026-03-14T12:00Z"),
        iso("2026-03-14T18:00Z"),
    )


def test_on_cycle_gives_weights_one_and_zero():
    t = iso("2026-03-14T12:00:00Z")
    cycles = gdas_cycles(t)
    assert cycles == (iso("2026-03-14T12:00Z"), iso("2026-03-14T18:00Z"))
    assert cycle_weights(t, cycles) == (1.0, 0.0)


def test_18z_rolls_to_next_day():
    assert gdas_cycles(iso("2026-03-14T21:02Z"))[1] == iso("2026-03-15T00:00Z")


def test_non_utc_offset_is_converted():
    assert gdas_cycles(iso("2026-03-14T01:00+05:00")) == (
        iso("2026-03-13T18:00Z"),
        iso("2026-03-14T00:00Z"),
    )


def test_naive_rejected():
    with pytest.raises(ValueError, match="timezone"):
        gdas_cycles(dt.datetime(2026, 3, 14, 15))


def test_weights_midpoint():
    t = iso("2026-03-14T15:00Z")
    assert cycle_weights(t, gdas_cycles(t)) == (0.5, 0.5)


def test_weights_reject_time_outside_bracket():
    with pytest.raises(ValueError):
        cycle_weights(
            dt.datetime(2026, 3, 14, 19, tzinfo=dt.UTC),
            (iso("2026-03-14T12:00Z"), iso("2026-03-14T18:00Z")),
        )


def test_gdas_files_per_mode():
    t = utc(13)
    historical = (GdasFile(utc(12), 0), GdasFile(utc(18), 0))
    forward = (GdasFile(utc(12), 0), GdasFile(utc(12), 6))
    assert gdas_files(t, "historical") == {"historical": historical}
    assert gdas_files(t, "forward") == {"forward": forward}
    assert list(gdas_files(t, "auto").items()) == [
        ("historical", historical),
        ("forward", forward),
    ]


def test_forward_18z_stays_on_same_day():
    ((_, later),) = gdas_files(utc(19), "forward").values()
    assert later == GdasFile(utc(18), 6)
    assert later.valid_time == utc(24)


def test_on_cycle_forward_still_needs_f006():
    pair = gdas_files(utc(12), "forward")["forward"]
    assert pair[1] == GdasFile(utc(12), 6)
    assert cycle_weights(utc(12), (pair[0].valid_time, pair[1].valid_time)) == (
        1.0,
        0.0,
    )


@pytest.mark.parametrize(
    ("pair", "expected"),
    [
        ((GdasFile(utc(12), 0), GdasFile(utc(18), 0)), "historical"),
        ((GdasFile(utc(12), 6), GdasFile(utc(12), 0)), "forward"),
    ],
)
def test_mode_of(pair, expected):
    assert mode_of(pair) == expected


@pytest.mark.parametrize(
    "pair",
    [
        (GdasFile(utc(6), 6), GdasFile(utc(18), 0)),
        (GdasFile(utc(12), 6), GdasFile(utc(18), 0)),
        (GdasFile(utc(12), 0), GdasFile(utc(24), 0)),
        (GdasFile(utc(13), 0), GdasFile(utc(13), 6)),
        (GdasFile(utc(12), 0), GdasFile(utc(12), 0)),
    ],
)
def test_mode_of_rejects(pair):
    with pytest.raises(ValueError, match="GDAS"):
        mode_of(pair)


def test_forecast_hour_must_be_0_or_6():
    with pytest.raises(ValueError, match="forecast hour"):
        GdasFile(utc(12), 3)
