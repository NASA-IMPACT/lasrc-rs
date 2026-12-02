import datetime as dt

import h5py
import numpy as np
import pytest
from conftest import F00, F00F06, F06
from lasrc.aux import load_auxiliary_data
from lasrc_ancillary.cmg import CMG_LAT, CMG_LON
from lasrc_ancillary.providers.gdas.convert import (
    gdas_to_interchange,
    interpolate_to_cmg,
)
from lasrc_ancillary.providers.gdas.grib import GRIDS, GdasField

T0 = dt.datetime(2026, 3, 14, 12, tzinfo=dt.UTC)
T0_FIXTURE = dt.datetime(2026, 11, 15, 3, tzinfo=dt.UTC)
T1 = T0 + dt.timedelta(hours=6)


def grid(step):
    nrows, ncols = GRIDS[step]
    return 90.0 - step * np.arange(nrows), -180.0 + step * np.arange(ncols)


def field(t, step, fn, forecast_hour=0):
    lat, lon = grid(step)
    values = fn(lat[:, None], lon[None, :]) * np.ones((lat.size, lon.size))
    return GdasField(
        t,
        lat,
        lon,
        values,
        values * 10.0,
        source=f"{t:%H}Z",
        forecast_hour=forecast_hour,
    )


@pytest.mark.parametrize("step", [1.0, 0.25])
def test_linear_field_exact_away_from_seam(step):
    def fn(lat, lon):
        return 2.0 * lat + 0.5 * lon + 50.0

    pwat, tozne = interpolate_to_cmg([field(T0, step, fn), field(T1, step, fn)], T0)
    expected = fn(CMG_LAT[:, None], CMG_LON[None, :])
    m = CMG_LON < 180.0 - step
    assert np.allclose(pwat[:, m], expected[:, m], atol=1e-9)
    assert np.allclose(tozne[:, m], 10.0 * expected[:, m], atol=1e-8)


def test_constant_field_constant_across_seam():
    pwat, _ = interpolate_to_cmg(
        [field(T0, 1.0, lambda la, lo: 7.0), field(T1, 1.0, lambda la, lo: 7.0)], T0
    )
    assert np.allclose(pwat, 7.0)


def test_seam_interpolates_between_179e_and_180w():
    # 1.0 at 179E and 3.0 at 180W (= 180E): cells between 179E and 180E lie on the line
    def fn(lat, lon):
        return np.where(lon == -180.0, 3.0, np.where(lon == 179.0, 1.0, 0.0))

    pwat, _ = interpolate_to_cmg([field(T0, 1.0, fn), field(T1, 1.0, fn)], T0)
    j = np.where(CMG_LON > 179.0)[0]
    assert np.allclose(pwat[1800, j], 1.0 + 2.0 * (CMG_LON[j] - 179.0))


@pytest.mark.parametrize("step", [1.0, 0.25])
def test_delta_stays_local(step):
    def fn(lat, lon):
        return np.where((lat == 10.0) & (lon == 20.0), 1.0, 0.0)

    pwat, _ = interpolate_to_cmg([field(T0, step, fn), field(T1, step, fn)], T0)
    rows, cols = np.nonzero(pwat)
    assert np.all(np.abs(CMG_LAT[rows] - 10.0) < step)
    assert np.all(np.abs(CMG_LON[cols] - 20.0) < step)
    near = (np.abs(CMG_LAT - 10.0) < step)[:, None] & (np.abs(CMG_LON - 20.0) < step)[
        None, :
    ]
    assert np.count_nonzero(pwat) == np.count_nonzero(near)
    i, j = np.unravel_index(np.argmax(pwat), pwat.shape)
    assert abs(CMG_LAT[i] - 10.0) == pytest.approx(0.025)
    assert abs(CMG_LON[j] - 20.0) == pytest.approx(0.025)


@pytest.mark.parametrize(
    ("t", "expected"),
    [
        (T0, 10.0),
        (T0 + dt.timedelta(hours=2), 12.0),
        (T0 + dt.timedelta(hours=5), 15.0),
    ],
)
def test_time_weights(t, expected):
    f0 = field(T0, 1.0, lambda la, lo: 10.0)
    f1 = field(T1, 1.0, lambda la, lo: 16.0)
    pwat, _ = interpolate_to_cmg([f0, f1], t)
    assert np.allclose(pwat, expected)


def test_reverse_order_accepted():
    f0 = field(T0, 1.0, lambda la, lo: 10.0)
    f1 = field(T1, 1.0, lambda la, lo: 16.0)
    t = T0 + dt.timedelta(hours=3)
    a, _ = interpolate_to_cmg([f0, f1], t)
    b, _ = interpolate_to_cmg([f1, f0], t)
    assert np.array_equal(a, b)


@pytest.mark.parametrize(
    ("later", "t"),
    [
        (T0 + dt.timedelta(hours=12), T0 + dt.timedelta(hours=3)),  # 12 hours apart
        (T1, T1 + dt.timedelta(minutes=1)),  # after the later cycle
        (T1, T1),  # exactly on the later cycle, which needs T1 and T1 + 6 h
    ],
)
def test_rejects_files_that_do_not_bracket(later, t):
    fields = [field(T0, 1.0, lambda la, lo: 1.0), field(later, 1.0, lambda la, lo: 1.0)]
    with pytest.raises(ValueError, match="needs the valid times"):
        interpolate_to_cmg(fields, t)


def test_rejects_mixed_resolutions():
    f0 = field(T0, 1.0, lambda la, lo: 1.0)
    f1 = field(T1, 0.25, lambda la, lo: 1.0)
    with pytest.raises(ValueError, match="grid"):
        interpolate_to_cmg([f0, f1], T0)


def test_rejects_wrong_number_of_fields():
    with pytest.raises(ValueError, match="two"):
        interpolate_to_cmg([field(T0, 1.0, lambda la, lo: 1.0)], T0)


def test_not_bracketing_message_names_files_and_cycles():
    fields = [field(T0, 1.0, lambda la, lo: 1.0), field(T1, 1.0, lambda la, lo: 1.0)]
    with pytest.raises(ValueError) as exc:
        interpolate_to_cmg(fields, T1 + dt.timedelta(hours=2))
    assert str(exc.value).splitlines() == [
        "GDAS files do not bracket the acquisition time 2026-03-14T20:00:00Z:",
        "  12Z: valid 2026-03-14T12:00Z",
        "  18Z: valid 2026-03-14T18:00Z",
        "It needs the valid times 2026-03-14T18:00Z and 2026-03-15T00:00Z.",
    ]


def test_gdas_files_load_in_lasrc(tmp_path):
    out = gdas_to_interchange([F00, F06], T0_FIXTURE, tmp_path / "g.h5")
    with h5py.File(out, "r") as f:
        assert f.attrs["ANCILLARY_WATER_VAPOR"] == f.attrs["ANCILLARY_OZONE"] == "GDAS"
        assert list(f.attrs["valid_times"]) == [
            "2026-11-15T00:00:00Z",
            "2026-11-15T06:00:00Z",
        ]
    aux = load_auxiliary_data(str(out), "VIIRS")
    assert aux["wv"].shape == aux["oz"].shape == (3600 * 7200,)
    # PWAT up to 100 kg m-2 is DN 1000, and 100 to 637.5 DU of ozone is DN 40 to 255
    assert aux["wv"].min() >= 1 and aux["wv"].max() <= 1000
    assert aux["oz"].min() >= 40 and aux["oz"].max() <= 255


def test_rejects_mixed_pair():
    # valid times bracket the acquisition, but f006 of the cycle before is not a mode
    fields = [
        field(T0, 1.0, lambda la, lo: 1.0, forecast_hour=6),
        field(T1, 1.0, lambda la, lo: 1.0),
    ]
    with pytest.raises(ValueError, match="forward pair"):
        interpolate_to_cmg(fields, T0 + dt.timedelta(hours=1))


def test_forward_pair_records_mode(tmp_path):
    out = gdas_to_interchange([F00, F00F06], T0_FIXTURE, tmp_path / "g.h5")
    with h5py.File(out, "r") as f:
        assert f.attrs["gdas_mode"] == "forward"
        assert list(f.attrs["forecast_hours"]) == [0, 6]
        assert list(f.attrs["reference_times"]) == ["2026-11-15T00:00:00Z"] * 2
        assert list(f.attrs["valid_times"]) == [
            "2026-11-15T00:00:00Z",
            "2026-11-15T06:00:00Z",
        ]


def test_historical_pair_records_mode(tmp_path):
    out = gdas_to_interchange([F00, F06], T0_FIXTURE, tmp_path / "g.h5")
    with h5py.File(out, "r") as f:
        assert f.attrs["gdas_mode"] == "historical"
        assert list(f.attrs["forecast_hours"]) == [0, 0]
        assert list(f.attrs["reference_times"]) == [
            "2026-11-15T00:00:00Z",
            "2026-11-15T06:00:00Z",
        ]


@pytest.mark.parametrize(
    ("paths", "mode", "found"),
    [((F00, F00F06), "historical", "forward"), ((F00, F06), "forward", "historical")],
)
def test_explicit_mode_must_match_files(tmp_path, paths, mode, found):
    out = tmp_path / "g.h5"
    with pytest.raises(ValueError, match=f"{found} pair, not a {mode} pair"):
        gdas_to_interchange(list(paths), T0_FIXTURE, out, mode=mode)
    assert not out.exists()
