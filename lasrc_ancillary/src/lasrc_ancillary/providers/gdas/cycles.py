"""GDAS cycle and file selection.

GDAS runs every 6 hours (00, 06, 12, 18 UTC). Each cycle is one instant for the whole globe, so
the files a granule needs depend only on its UTC acquisition time. With ``c1`` the cycle at or
before the acquisition and ``c2`` the one 6 hours later, two pairs of files bracket it:

- ``historical``: the 0-hour files of ``c1`` and ``c2``.
- ``forward``: the 0-hour and 6 hour forecast files of ``c1``, published hours before ``c2``.
"""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, get_args

from lasrc_ancillary.acquisition import to_utc

CYCLE = dt.timedelta(hours=6)
FORECAST_HOURS = (0, 6)

Mode = Literal["auto", "forward", "historical"]
MODES: tuple[Mode, ...] = get_args(Mode)
PairMode = Literal["historical", "forward"]
# Order of preference in auto mode
PAIR_MODES: tuple[PairMode, ...] = get_args(PairMode)


@dataclass(frozen=True, order=True)
class GdasFile:
    """One GDAS file: the cycle (reference time, UTC) of its run and its forecast hour."""

    cycle: dt.datetime
    forecast_hour: int

    def __post_init__(self) -> None:
        if self.forecast_hour not in FORECAST_HOURS:
            raise ValueError(
                f"GDAS forecast hour must be one of {FORECAST_HOURS}, got {self.forecast_hour}"
            )

    @property
    def valid_time(self) -> dt.datetime:
        return self.cycle + dt.timedelta(hours=self.forecast_hour)

    def __str__(self) -> str:
        return f"{to_utc(self.cycle):%Y-%m-%dT%H:%MZ} f{self.forecast_hour:03d}"


def gdas_cycles(acquisition_time: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """The GDAS cycle times at or before, and 6 hours after, acquisition_time (UTC)."""
    t = to_utc(acquisition_time)
    cycle1 = t.replace(hour=t.hour - t.hour % 6, minute=0, second=0, microsecond=0)
    return cycle1, cycle1 + CYCLE


def cycle_weights(
    acquisition_time: dt.datetime, cycles: tuple[dt.datetime, dt.datetime]
) -> tuple[float, float]:
    """Linear interpolation weights of the two cycles at acquisition_time."""
    t = to_utc(acquisition_time)
    t1, t2 = (to_utc(c) for c in cycles)
    if not t1 <= t <= t2 or t1 == t2:
        raise ValueError(f"{t.isoformat()} is not within the cycles {t1} to {t2}")

    w2 = (t - t1) / (t2 - t1)
    return 1.0 - w2, w2


def _pair(cycle1: dt.datetime, mode: PairMode) -> tuple[GdasFile, GdasFile]:
    if mode == "historical":
        return GdasFile(cycle1, 0), GdasFile(cycle1 + CYCLE, 0)
    return GdasFile(cycle1, 0), GdasFile(cycle1, 6)


def _pair_modes(mode: Mode) -> tuple[PairMode, ...]:
    if mode == "auto":
        return PAIR_MODES
    if mode in PAIR_MODES:
        return (mode,)
    raise ValueError(f"mode must be one of {MODES}, got {mode!r}")


def forecast_hours(mode: Mode) -> tuple[int, ...]:
    """The forecast hours of every file a mode can use, sorted."""
    cycle = dt.datetime(2000, 1, 1, tzinfo=dt.UTC)
    return tuple(
        sorted({f.forecast_hour for m in _pair_modes(mode) for f in _pair(cycle, m)})
    )


def gdas_files(
    acquisition_time: dt.datetime, mode: Mode
) -> dict[PairMode, tuple[GdasFile, GdasFile]]:
    """The candidate pairs of files for ``acquisition_time``, in order of preference."""
    cycle1 = gdas_cycles(acquisition_time)[0]
    return {m: _pair(cycle1, m) for m in _pair_modes(mode)}


def mode_of(pair: Sequence[GdasFile]) -> PairMode:
    """The mode of a pair of files, in any order. Raises ValueError for any other pair."""
    if len(pair) == 2:
        first = min(pair)
        c = to_utc(first.cycle)
        on_cycle = c == c.replace(
            hour=c.hour - c.hour % 6, minute=0, second=0, microsecond=0
        )
        for mode in PAIR_MODES:
            if on_cycle and sorted(pair) == list(_pair(first.cycle, mode)):
                return mode
    files = ", ".join(str(f) for f in pair)
    raise ValueError(
        f"GDAS files {files} are not a forward pair (0-hour and 6 hour forecast of one cycle) "
        "or a historical pair (0-hour of two consecutive cycles)"
    )


def gdas_files_for_windows(
    windows: list[tuple[dt.datetime, dt.datetime]], mode: Mode
) -> dict[PairMode, list[GdasFile]]:
    """Per candidate mode, every file needed by an acquisition anywhere in any of the windows."""
    files: dict[PairMode, set[GdasFile]] = {m: set() for m in _pair_modes(mode)}
    for start, end in windows:
        cycle1, last = gdas_cycles(start)[0], gdas_cycles(end)[0]
        while cycle1 <= last:
            for m, found in files.items():
                found.update(_pair(cycle1, m))
            cycle1 += CYCLE
    return {m: sorted(found) for m, found in files.items()}
