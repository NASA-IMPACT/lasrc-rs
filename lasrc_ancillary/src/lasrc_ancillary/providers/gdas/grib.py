"""Read and check the PWAT and TOZNE fields of a GDAS 0-hour or 6 hour forecast GRIB2 file.

Uses the GDAL GRIB driver bundled with rasterio. GDAL reports the GDAS grid points as pixel
centers, with the grid shifted to start at longitude -180.
"""

import datetime as dt
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio

from lasrc_ancillary.providers.gdas.cycles import FORECAST_HOURS, GdasFile

# grid spacing in degrees -> (rows, columns)
GRIDS = {1.0: (181, 360), 0.25: (721, 1440)}
LEVEL = "0-EATM"


@dataclass(frozen=True)
class GdasField:
    valid_time: dt.datetime
    lat: np.ndarray
    lon: np.ndarray
    pwat: np.ndarray
    tozne: np.ndarray
    source: str
    forecast_hour: int = 0

    @property
    def reference_time(self) -> dt.datetime:
        return self.valid_time - dt.timedelta(hours=self.forecast_hour)

    @property
    def file(self) -> GdasFile:
        return GdasFile(self.reference_time, self.forecast_hour)


def read_gdas(path: Path) -> GdasField:
    """PWAT (kg m-2) and TOZNE (DU) from a GDAS file, on its grid points, as float64."""
    path = Path(path)
    name = path.name
    with rasterio.open(path) as ds:
        bands: dict[str, list[int]] = {"PWAT": [], "TOZNE": []}
        for i in range(1, ds.count + 1):
            tags = ds.tags(i)
            element = tags.get("GRIB_ELEMENT")
            if element in bands and tags.get("GRIB_SHORT_NAME") == LEVEL:
                bands[element].append(i)
        for element, found in bands.items():
            if len(found) != 1:
                raise ValueError(
                    f"{name}: expected one {element} band at {LEVEL}, found {len(found)}"
                )
        allowed = {str(h * 3600) for h in FORECAST_HOURS}
        times = set()
        for element, (i,) in bands.items():
            tags = ds.tags(i)
            forecast = tags.get("GRIB_FORECAST_SECONDS")
            if forecast is None or forecast not in allowed:
                raise ValueError(
                    f"{name}: {element} forecast seconds is {forecast}, expected one of "
                    f"{sorted(allowed, key=int)} (0-hour or 6 hour forecast)"
                )
            valid, reference = int(tags["GRIB_VALID_TIME"]), int(tags["GRIB_REF_TIME"])
            if valid - reference != int(forecast):
                raise ValueError(
                    f"{name}: {element} reference time {reference} is not its valid time "
                    f"{valid} minus forecast seconds {forecast}"
                )
            times.add((valid, int(forecast)))
        if len(times) != 1:
            raise ValueError(
                f"{name}: PWAT and TOZNE have different valid times or forecast hours"
            )
        valid, seconds = times.pop()

        t = ds.transform
        step = t.a
        if (
            step not in GRIDS
            or ds.shape != GRIDS[step]
            or t.e != -step
            or t.b != 0
            or t.d != 0
            or t.c != -180.0 - step / 2
            or t.f != 90.0 + step / 2
        ):
            raise ValueError(
                f"{name}: unexpected grid {ds.shape} with transform {tuple(t)[:6]}, expected "
                "a global regular grid at 1 or 0.25 degree starting at 90N, 180W"
            )

        pwat = ds.read(bands["PWAT"][0]).astype(np.float64)
        tozne = ds.read(bands["TOZNE"][0]).astype(np.float64)

    if not (np.isfinite(pwat).all() and np.isfinite(tozne).all()):
        raise ValueError(f"{name}: PWAT or TOZNE has values that are not finite")

    nrows, ncols = GRIDS[step]
    return GdasField(
        valid_time=dt.datetime.fromtimestamp(valid, tz=dt.UTC),
        lat=90.0 - step * np.arange(nrows),
        lon=-180.0 + step * np.arange(ncols),
        pwat=pwat,
        tozne=tozne,
        source=str(path),
        forecast_hour=seconds // 3600,
    )
