"""Convert a pair of GDAS files to the interchange file for one acquisition: the processing job's entry point.

The pair is a forward or historical pair (``lasrc_ancillary.providers.gdas.cycles``). Linear in
time between the valid times that bracket the acquisition, then bilinear in space onto the CMG
grid.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from lasrc_ancillary import interchange
from lasrc_ancillary.acquisition import to_utc
from lasrc_ancillary.cmg import to_cmg
from lasrc_ancillary.providers.gdas.cycles import (
    Mode,
    PairMode,
    cycle_weights,
    gdas_cycles,
    mode_of,
)
from lasrc_ancillary.providers.gdas.fetch import (
    NODD_BUCKET,
    Resolution,
    fetch_gdas_pair,
)
from lasrc_ancillary.providers.gdas.grib import GdasField, read_gdas

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

log = logging.getLogger(__name__)

SOURCE = "GDAS"


def _iso_minutes(t: dt.datetime) -> str:
    return to_utc(t).strftime("%Y-%m-%dT%H:%MZ")


def _name(field: GdasField) -> str:
    return Path(field.source).name


def _check_pair(
    fields: Sequence[GdasField], acquisition_time: dt.datetime
) -> tuple[GdasField, GdasField, PairMode]:
    """The fields in valid-time order and their pair mode, after checking they can be used.

    They must bracket ``acquisition_time``, be a forward or historical pair, and share a grid.
    """
    if len(fields) != 2:
        raise ValueError(f"expected two GDAS fields, got {len(fields)}")

    f1, f2 = sorted(fields, key=lambda f: f.valid_time)
    t = to_utc(acquisition_time)
    needed = gdas_cycles(t)
    if (f1.valid_time, f2.valid_time) != needed:
        files = "\n".join(
            f"  {_name(f)}: valid {_iso_minutes(f.valid_time)}" for f in (f1, f2)
        )
        raise ValueError(
            f"GDAS files do not bracket the acquisition time {t:%Y-%m-%dT%H:%M:%SZ}:\n"
            f"{files}\n"
            f"It needs the valid times {_iso_minutes(needed[0])} and "
            f"{_iso_minutes(needed[1])}."
        )

    pair_mode = mode_of((f1.file, f2.file))

    if f1.pwat.shape != f2.pwat.shape or not np.array_equal(f1.lon, f2.lon):
        raise ValueError(
            f"GDAS fields are on different grids: {f1.source}, {f2.source}"
        )
    return f1, f2, pair_mode


def _interpolate(
    f1: GdasField, f2: GdasField, acquisition_time: dt.datetime
) -> tuple[np.ndarray, np.ndarray]:
    w1, w2 = cycle_weights(acquisition_time, (f1.valid_time, f2.valid_time))
    pwat = to_cmg(w1 * f1.pwat + w2 * f2.pwat, f1.lat, f1.lon)
    tozne = to_cmg(w1 * f1.tozne + w2 * f2.tozne, f1.lat, f1.lon)
    return pwat, tozne


def interpolate_to_cmg(
    fields: Sequence[GdasField], acquisition_time: dt.datetime
) -> tuple[np.ndarray, np.ndarray]:
    """PWAT and TOZNE at ``acquisition_time`` on the CMG grid (3600 x 7200, float64)."""
    f1, f2, _ = _check_pair(fields, acquisition_time)
    return _interpolate(f1, f2, acquisition_time)


def gdas_to_interchange(
    paths: Sequence[Path],
    acquisition_time: dt.datetime,
    dest: Path,
    mode: Mode = "auto",
) -> Path:
    """Interpolate a pair of GDAS files to ``acquisition_time`` and write the interchange file.

    With ``mode`` ``forward`` or ``historical``, the files must be a pair of that mode.
    """
    f1, f2, pair_mode = _check_pair(
        [read_gdas(Path(p)) for p in paths], acquisition_time
    )
    if mode not in ("auto", pair_mode):
        raise ValueError(
            f"GDAS files {_name(f1)}, {_name(f2)} are a {pair_mode} pair, not a {mode} pair"
        )

    fields = (f1, f2)
    pwat, tozne = _interpolate(f1, f2, acquisition_time)
    weights = cycle_weights(
        acquisition_time, (fields[0].valid_time, fields[1].valid_time)
    )
    valid_times = [interchange.iso(field.valid_time) for field in fields]
    log.info(
        "GDAS %s pair, valid times %s and %s, weights %.4f and %.4f",
        pair_mode,
        *valid_times,
        *weights,
    )
    return interchange.write(
        dest,
        pwat,
        tozne,
        acquisition_time=acquisition_time,
        water_vapor_source=SOURCE,
        ozone_source=SOURCE,
        attrs={
            "source_files": ", ".join(field.source for field in fields),
            "gdas_mode": pair_mode,
            "reference_times": [interchange.iso(f.reference_time) for f in fields],
            "forecast_hours": [field.forecast_hour for field in fields],
            "valid_times": valid_times,
            "weights": list(weights),
        },
    )


def prepare_gdas(
    acquisition_time: dt.datetime,
    dest: Path,
    *,
    s3_client: S3Client,
    work_dir: Path,
    mode: Mode = "auto",
    resolution: Resolution = "1p00",
    bucket: str = NODD_BUCKET,
    now: Callable[[], dt.datetime] | None = None,
) -> Path:
    """Fetch the GDAS files for ``acquisition_time`` and write the interchange file to ``dest``."""
    pair_mode, paths = fetch_gdas_pair(
        acquisition_time,
        s3_client,
        work_dir,
        mode=mode,
        resolution=resolution,
        bucket=bucket,
        now=now,
    )
    return gdas_to_interchange(paths, acquisition_time, dest, mode=pair_mode)
