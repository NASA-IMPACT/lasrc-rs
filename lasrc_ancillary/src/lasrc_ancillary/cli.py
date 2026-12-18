"""Command-line interface: ``lasrc-ancillary gdas``.

Exits 0 on success and 1 on error (2 for usage errors). Missing GDAS cycles are reported as
``GDAS_MISSING`` lines on stderr, whose ``status`` says whether a retry could help.
"""

from __future__ import annotations

import datetime as dt
import logging
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import boto3
import click
from botocore.config import Config

from lasrc_ancillary.acquisition import read_acquisition_time
from lasrc_ancillary.providers.gdas.convert import gdas_to_interchange, prepare_gdas
from lasrc_ancillary.providers.gdas.cycles import MODES, Mode
from lasrc_ancillary.providers.gdas.fetch import (
    NODD_BUCKET,
    RESOLUTIONS,
    GdasUnavailable,
    Resolution,
)

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

# Every format requires a timezone. %z accepts "Z" as well as offsets such as +00:00.
ISO_FORMATS = ["%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M%z"]


def default_s3_client() -> S3Client:
    """A boto3 S3 client with the default AWS credential chain.

    The NODD bucket is public, so any AWS credentials can read it. Throttling and transient
    network errors are retried (botocore's standard mode).
    """
    config = Config(retries={"mode": "standard", "total_max_attempts": 10})
    return boto3.client("s3", config=config)


@click.group()
def main() -> None:
    """Find, fetch and convert ancillary inputs for lasrc."""
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )


@main.command()
@click.option(
    "--acquisition-time",
    type=click.DateTime(formats=ISO_FORMATS),
    help="ISO 8601 time with a timezone, such as 2026-03-14T15:12:34Z.",
)
@click.option(
    "--metadata",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Landsat *_MTL.txt or Sentinel-2 tile MTD_TL.xml to read the time from.",
)
@click.option(
    "--mode",
    type=click.Choice(MODES),
    default="auto",
    show_default=True,
    envvar="LASRC_ANCILLARY_GDAS_MODE",
    show_envvar=True,
    help=(
        "forward: 0-hour and 6 hour forecast of the cycle before the acquisition (low latency). "
        "historical: 0-hour of the cycles before and after it. "
        "auto: historical when published, otherwise forward."
    ),
)
@click.option(
    "--resolution", type=click.Choice(RESOLUTIONS), default="1p00", show_default=True
)
@click.option(
    "--bucket",
    default=NODD_BUCKET,
    show_default=True,
    envvar="LASRC_ANCILLARY_GDAS_BUCKET",
    show_envvar=True,
    help="S3 bucket with the NODD GDAS layout, for example a mirror for testing.",
)
@click.option(
    "--work-dir",
    type=click.Path(file_okay=False, path_type=Path),
    help="Where fetched GDAS files go (default: a temporary directory).",
)
@click.argument(
    "grib", nargs=-1, type=click.Path(exists=True, dir_okay=False, path_type=Path)
)
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@click.pass_context
def gdas(
    ctx: click.Context,
    acquisition_time: dt.datetime | None,
    metadata: Path | None,
    mode: Mode,
    resolution: Resolution,
    bucket: str,
    work_dir: Path | None,
    grib: tuple[Path, ...],
    output: Path,
) -> None:
    """GDAS water vapor and ozone as the interchange file for lasrc --wv-oz-hdf.

    GRIB is the two GDAS files of a forward or historical pair for the acquisition time, which
    sets the mode (--mode only checks it). Without them, they are fetched from the bucket.
    """
    if (acquisition_time is None) == (metadata is None):
        raise click.UsageError("give exactly one of --acquisition-time or --metadata")

    if len(grib) not in (0, 2):
        raise click.UsageError("give the two GDAS files, or none to fetch them")

    if acquisition_time is None:
        assert metadata is not None
        acquisition_time = read_acquisition_time(metadata)

    if grib:
        try:
            gdas_to_interchange(list(grib), acquisition_time, output, mode=mode)
        except ValueError as e:
            raise click.ClickException(str(e)) from e
        return

    with tempfile.TemporaryDirectory() as tmp:
        work = work_dir or Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        try:
            prepare_gdas(
                acquisition_time,
                output,
                s3_client=default_s3_client(),
                work_dir=work,
                mode=mode,
                resolution=resolution,
                bucket=bucket,
                now=(ctx.obj or {}).get("now"),
            )
        except GdasUnavailable as e:
            click.echo(str(e), err=True)
            ctx.exit(1)
