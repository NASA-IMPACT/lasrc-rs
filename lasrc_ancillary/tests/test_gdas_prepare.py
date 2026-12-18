import datetime as dt

import h5py
import pytest
from conftest import K00, K00F06, K06
from lasrc_ancillary.providers.gdas.convert import prepare_gdas
from lasrc_ancillary.providers.gdas.cycles import GdasFile
from lasrc_ancillary.providers.gdas.fetch import (
    GdasMissing,
    GdasNotYetPublished,
    fetch_gdas_pair,
)

T = dt.datetime(2026, 11, 15, 3, tzinfo=dt.UTC)


def utc(*args):
    return dt.datetime(*args, tzinfo=dt.UTC)


def prepare(s3, tmp_path, **kwargs):
    return prepare_gdas(T, tmp_path / "g.h5", s3_client=s3, work_dir=tmp_path, **kwargs)


def test_fetch(nodd, tmp_path):
    out = prepare(nodd(K00, K06), tmp_path)
    with h5py.File(out, "r") as f:
        assert f.attrs["acquisition_time"] == "2026-11-15T03:00:00Z"
        assert f.attrs["gdas_mode"] == "historical"


def test_prepare_forward(nodd, tmp_path):
    out = prepare(nodd(K00, K00F06), tmp_path)
    with h5py.File(out, "r") as f:
        assert f.attrs["gdas_mode"] == "forward"


def test_not_yet_published(nodd, tmp_path):
    with pytest.raises(GdasNotYetPublished) as exc:
        prepare(nodd(K00), tmp_path, now=lambda: utc(2026, 11, 15, 8))
    assert exc.value.mode == "auto"
    assert exc.value.missing == {
        "historical": [GdasFile(utc(2026, 11, 15, 6), 0)],
        "forward": [GdasFile(utc(2026, 11, 15, 0), 6)],
    }
    assert str(exc.value).splitlines() == [
        (
            "GDAS_MISSING status=not-yet-published mode=auto pair=historical "
            "cycle=2026-11-15T06:00Z forecast_hour=0 valid=2026-11-15T06:00Z resolution=1p00 "
            "acquisition=2026-11-15T03:00:00Z searched=s3://noaa-gfs-bdp-pds/gdas.20261115/06/"
        ),
        (
            "GDAS_MISSING status=not-yet-published mode=auto pair=forward "
            "cycle=2026-11-15T00:00Z forecast_hour=6 valid=2026-11-15T06:00Z resolution=1p00 "
            "acquisition=2026-11-15T03:00:00Z searched=s3://noaa-gfs-bdp-pds/gdas.20261115/00/"
        ),
    ]
    assert not (tmp_path / "g.h5").exists()


def test_missing_past_cutoff(nodd, tmp_path):
    with pytest.raises(GdasMissing) as exc:
        prepare(nodd(), tmp_path, now=lambda: utc(2026, 11, 16, 7))
    assert [line.split()[1:6] for line in str(exc.value).splitlines()] == [
        [
            "status=missing-past-cutoff",
            "mode=auto",
            "pair=historical",
            "cycle=2026-11-15T00:00Z",
            "forecast_hour=0",
        ],
        [
            "status=missing-past-cutoff",
            "mode=auto",
            "pair=historical",
            "cycle=2026-11-15T06:00Z",
            "forecast_hour=0",
        ],
        [
            "status=missing-past-cutoff",
            "mode=auto",
            "pair=forward",
            "cycle=2026-11-15T00:00Z",
            "forecast_hour=0",
        ],
        [
            "status=missing-past-cutoff",
            "mode=auto",
            "pair=forward",
            "cycle=2026-11-15T00:00Z",
            "forecast_hour=6",
        ],
    ]


def test_auto_prefers_historical(nodd, tmp_path):
    mode, paths = fetch_gdas_pair(T, nodd(K00, K06, K00F06), tmp_path)
    assert mode == "historical"
    assert [p.name for p in paths] == [K00.replace("/", "_"), K06.replace("/", "_")]


def test_auto_falls_back_to_forward(nodd, tmp_path):
    mode, paths = fetch_gdas_pair(T, nodd(K00, K00F06), tmp_path)
    assert mode == "forward"
    assert [p.name for p in paths] == [K00.replace("/", "_"), K00F06.replace("/", "_")]


@pytest.mark.parametrize(
    ("mode", "keys"), [("historical", (K00, K00F06)), ("forward", (K00, K06))]
)
def test_explicit_modes_never_fall_back(nodd, tmp_path, mode, keys):
    with pytest.raises(GdasNotYetPublished) as exc:
        fetch_gdas_pair(
            T, nodd(*keys), tmp_path, mode=mode, now=lambda: utc(2026, 11, 15, 8)
        )
    assert list(exc.value.missing) == [mode]


def test_auto_needs_c1_f000(nodd, tmp_path):
    with pytest.raises(GdasNotYetPublished) as exc:
        fetch_gdas_pair(
            T, nodd(K06, K00F06), tmp_path, now=lambda: utc(2026, 11, 15, 8)
        )
    c1 = GdasFile(utc(2026, 11, 15, 0), 0)
    assert exc.value.missing == {"historical": [c1], "forward": [c1]}
