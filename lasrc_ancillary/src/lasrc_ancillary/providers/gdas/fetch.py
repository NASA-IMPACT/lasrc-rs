"""Find and fetch GDAS files on the NOAA Open Data Dissemination (NODD) bucket.

The orchestration decides when to run from the granule ID (``lasrc_ancillary.acquisition`` and
``find_gdas``). The processing job works from the exact acquisition time and picks its own files
(``fetch_gdas_pair``), so a wrong estimate costs a retry, never a wrong result.

Standard library only, so the orchestration can run it in a Lambda. S3 access goes through any
client with boto3's ``list_objects_v2`` and ``get_object``, passed in by the caller.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self, get_args

from lasrc_ancillary.acquisition import to_utc
from lasrc_ancillary.providers.gdas.cycles import (
    GdasFile,
    Mode,
    PairMode,
    forecast_hours,
    gdas_cycles,
    gdas_files,
)

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

NODD_BUCKET = "noaa-gfs-bdp-pds"
# SNS topic for new objects in the NODD bucket, one message per object
NODD_TOPIC_ARN = "arn:aws:sns:us-east-1:123901341784:NewGFSObject"
Resolution = Literal["1p00", "0p25"]
RESOLUTIONS: tuple[Resolution, ...] = get_args(Resolution)
VARIABLES = ("PWAT", "TOZNE")
RETRY_CUTOFF = dt.timedelta(hours=24)


def _name_pattern(
    hh: str, resolution: Resolution, forecast_hour: int
) -> re.Pattern[str]:
    # The key layout changed over time (see docs/gdas-support.md): gdas1.tHHz.pgrbfFF.grib2
    # (1 degree only, until early 2015), then gdas1. and later gdas. with pgrb2.RES.fFFF, and
    # an atmos/ directory from early 2021.
    forms = [rf"pgrb2\.{resolution}\.f{forecast_hour:03d}"]
    if resolution == "1p00":
        forms.append(rf"pgrbf{forecast_hour:02d}\.grib2")
    return re.compile(rf"^gdas1?\.t{hh}z\.(?:{'|'.join(forms)})$")


def sns_filter_policy(
    mode: Mode = "auto", resolution: Resolution = "1p00"
) -> dict[str, Any]:
    """SNS filter policy that passes the events of the GDAS files ``mode`` can use.

    Use it on a subscription to ``NODD_TOPIC_ARN`` with ``FilterPolicyScope`` ``MessageBody``.
    It matches the ``.idx`` inventory of each file. NOAA writes the inventory after the GRIB
    file, so ``fetch_gdas`` can range-request the file when the event arrives. It matches the
    current key layout. Events exist only for new objects.
    """
    if resolution not in RESOLUTIONS:
        raise ValueError(f"resolution must be one of {RESOLUTIONS}, got {resolution!r}")

    keys = [
        {"wildcard": f"gdas.*.pgrb2.{resolution}.f{hour:03d}.idx"}
        for hour in forecast_hours(mode)
    ]
    return {
        "Records": {
            "eventName": [{"prefix": "ObjectCreated:"}],
            "s3": {"object": {"key": keys}},
        }
    }


def _list_keys(s3_client: S3Client, bucket: str, prefix: str) -> list[str]:
    keys: list[str] = []
    token = None
    while True:
        if token is None:
            page = s3_client.list_objects_v2(Bucket=bucket, Prefix=prefix)
        else:
            page = s3_client.list_objects_v2(
                Bucket=bucket, Prefix=prefix, ContinuationToken=token
            )
        keys.extend(obj["Key"] for obj in page.get("Contents", []))
        if not page.get("IsTruncated"):
            return keys
        token = page["NextContinuationToken"]


def cycle_prefix(cycle: dt.datetime) -> str:
    """The key prefix of a GDAS cycle directory, for example ``gdas.20261115/06/``."""
    c = to_utc(cycle)
    return f"gdas.{c:%Y%m%d}/{c.hour:02d}/"


def locate_gdas(
    files: Sequence[GdasFile],
    s3_client: S3Client,
    resolution: Resolution = "1p00",
    bucket: str = NODD_BUCKET,
) -> list[str | None]:
    """The key of each file, in order, with None for a file that isn't there."""
    if resolution not in RESOLUTIONS:
        raise ValueError(f"resolution must be one of {RESOLUTIONS}, got {resolution!r}")

    listings: dict[str, list[str]] = {}
    found: list[str | None] = []
    for file in files:
        prefix = cycle_prefix(file.cycle)
        hh = f"{to_utc(file.cycle).hour:02d}"
        if prefix not in listings:
            # A cycle directory since 2021 holds thousands of keys, so list only where the
            # files can be: files at its top level (older layouts) and atmos/ GRIB2 files
            # (current layout).
            listings[prefix] = [
                *_list_keys(s3_client, bucket, f"{prefix}gdas"),
                *_list_keys(s3_client, bucket, f"{prefix}atmos/gdas.t{hh}z.pgrb2"),
            ]
        pattern = _name_pattern(hh, resolution, file.forecast_hour)
        matches = sorted(
            key
            for key in listings[prefix]
            if pattern.match(key.removeprefix(prefix).removeprefix("atmos/"))
        )
        found.append(matches[-1] if matches else None)
    return found


def find_gdas(
    files: Sequence[GdasFile],
    s3_client: S3Client,
    resolution: Resolution = "1p00",
    bucket: str = NODD_BUCKET,
) -> list[str] | None:
    """The key of each file, in order, or None while any of them is missing."""
    keys = locate_gdas(files, s3_client, resolution, bucket)
    if any(key is None for key in keys):
        return None
    return [key for key in keys if key is not None]


def _idx_ranges(idx_text: str, key: str) -> list[tuple[int, int | None]]:
    entries = []
    for line in idx_text.splitlines():
        parts = line.split(":")
        if len(parts) >= 5:
            entries.append((int(parts[1]), parts[3], parts[4]))
    ranges = []
    for variable in VARIABLES:
        for i, (offset, name, level) in enumerate(entries):
            if name == variable and level.startswith("entire atmosphere"):
                end = entries[i + 1][0] - 1 if i + 1 < len(entries) else None
                ranges.append((offset, end))
                break
        else:
            raise ValueError(
                f"{key}.idx has no {variable} message for the entire atmosphere"
            )
    return ranges


def fetch_gdas(
    key: str, dest: Path, s3_client: S3Client, bucket: str = NODD_BUCKET
) -> Path:
    """Download the PWAT and TOZNE messages of ``key`` into ``dest``.

    With a ``.idx`` inventory, only the two messages are fetched, with range requests. Older
    files have no inventory, so the whole file is fetched.
    """
    dest = Path(dest)
    if key + ".idx" in _list_keys(s3_client, bucket, key + ".idx"):
        idx = s3_client.get_object(Bucket=bucket, Key=key + ".idx")["Body"].read()
        ranges = _idx_ranges(idx.decode(), key)
    else:
        ranges = [(0, None)]
    partial = dest.with_name(dest.name + ".partial")
    with open(partial, "wb") as f:
        for first, last in ranges:
            if (first, last) == (0, None):
                obj = s3_client.get_object(Bucket=bucket, Key=key)
            else:
                rng = f"bytes={first}-{'' if last is None else last}"
                obj = s3_client.get_object(Bucket=bucket, Key=key, Range=rng)
            f.write(obj["Body"].read())
    partial.replace(dest)
    return dest


def _iso_minutes(t: dt.datetime) -> str:
    return to_utc(t).strftime("%Y-%m-%dT%H:%MZ")


class GdasUnavailable(Exception):
    """GDAS files an acquisition needs are not in the bucket.

    The message has one ``GDAS_MISSING`` line per missing file of each candidate pair, in
    ``key=value`` form for log filters and alerts. ``mode`` is the requested mode and ``pair``
    the candidate pair the file belongs to.
    """

    status = "unavailable"
    mode: Mode
    missing: dict[PairMode, list[GdasFile]]

    @classmethod
    def from_missing(
        cls,
        acquisition_time: dt.datetime,
        mode: Mode,
        missing: dict[PairMode, list[GdasFile]],
        bucket: str,
        resolution: Resolution,
    ) -> Self:
        acquisition = to_utc(acquisition_time).strftime("%Y-%m-%dT%H:%M:%SZ")
        message = "\n".join(
            f"GDAS_MISSING status={cls.status} mode={mode} pair={pair} "
            f"cycle={_iso_minutes(f.cycle)} forecast_hour={f.forecast_hour} "
            f"valid={_iso_minutes(f.valid_time)} "
            f"resolution={resolution} acquisition={acquisition} "
            f"searched=s3://{bucket}/{cycle_prefix(f.cycle)}"
            for pair, files in missing.items()
            for f in files
        )
        error = cls(message)
        error.mode = mode
        error.missing = {pair: list(files) for pair, files in missing.items()}
        return error


class GdasNotYetPublished(GdasUnavailable):
    """Not published yet. Retry later."""

    status = "not-yet-published"


class GdasMissing(GdasUnavailable):
    """Still missing ``RETRY_CUTOFF`` after the later valid time, so likely a gap in the archive."""

    status = "missing-past-cutoff"


def fetch_gdas_pair(
    acquisition_time: dt.datetime,
    s3_client: S3Client,
    work_dir: Path,
    *,
    mode: Mode = "auto",
    resolution: Resolution = "1p00",
    bucket: str = NODD_BUCKET,
    now: Callable[[], dt.datetime] | None = None,
) -> tuple[PairMode, list[Path]]:
    """Download the first complete candidate pair for ``acquisition_time`` into ``work_dir``.

    Returns the mode of the pair used and the two paths. Raises ``GdasNotYetPublished`` while no
    candidate pair is complete, and ``GdasMissing`` once that is still so ``RETRY_CUTOFF`` after
    the later valid time.
    """
    candidates = gdas_files(acquisition_time, mode)
    files = sorted({f for pair in candidates.values() for f in pair})
    keys = dict(zip(files, locate_gdas(files, s3_client, resolution, bucket)))

    for pair_mode, pair in candidates.items():
        located = [keys[f] for f in pair]
        if all(key is not None for key in located):
            paths = [
                fetch_gdas(key, work_dir / key.replace("/", "_"), s3_client, bucket)
                for key in located
                if key is not None
            ]
            return pair_mode, paths

    missing = {
        m: [f for f in pair if keys[f] is None] for m, pair in candidates.items()
    }
    clock = now or (lambda: dt.datetime.now(dt.UTC))
    later = gdas_cycles(acquisition_time)[1]
    error = GdasNotYetPublished if clock() < later + RETRY_CUTOFF else GdasMissing
    raise error.from_missing(acquisition_time, mode, missing, bucket, resolution)
