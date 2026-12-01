"""Build landsat_thermal_window.npz from a Landsat scene and its C LaSRC output.

The fixture holds a 256x256 window of the Level-1 thermal DN and QA_PIXEL, the
scene's MTL thermal calibration constants, and C LaSRC v3.5.1.0's encoded
``bt_band10``/``bt_band11`` for the same window.

Usage:
    uv run python lasrc_py/tests/fixtures/make_landsat_thermal_fixture.py \\
        LEVEL1_SCENE_DIR C_OUTPUT_DIR [--row 418] [--col 3712]

LEVEL1_SCENE_DIR holds the ``*_B10.TIF``, ``*_B11.TIF``, ``*_QA_PIXEL.TIF`` and
``*_MTL.txt`` files. C_OUTPUT_DIR holds C LaSRC's ``*_bt_band10.img`` and
``*_bt_band11.img``.
"""

import argparse
from pathlib import Path

import numpy as np
import rasterio
from lasrc.io.landsat import _parse_landsat_mtl
from rasterio.windows import Window

SIZE = 256
OUTPUT = Path(__file__).parent / "landsat_thermal_window.npz"


def read_window(path: Path, row: int, col: int) -> np.ndarray:
    with rasterio.open(path) as src:
        return src.read(1, window=Window(col, row, SIZE, SIZE))


def one(directory: Path, pattern: str) -> Path:
    matches = sorted(directory.glob(pattern))
    if len(matches) != 1:
        raise FileNotFoundError(f"expected one {pattern} in {directory}")
    return matches[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("scene_dir", type=Path)
    parser.add_argument("c_dir", type=Path)
    parser.add_argument("--row", type=int, default=418)
    parser.add_argument("--col", type=int, default=3712)
    args = parser.parse_args()

    mtl = _parse_landsat_mtl(one(args.scene_dir, "*_MTL.txt"))
    arrays = {
        "qa_pixel": read_window(
            one(args.scene_dir, "*_QA_PIXEL.TIF"), args.row, args.col
        )
    }
    for band in (10, 11):
        arrays[f"b{band}"] = read_window(
            one(args.scene_dir, f"*_B{band}.TIF"), args.row, args.col
        )
        arrays[f"c_bt_band{band}"] = read_window(
            one(args.c_dir, f"*_bt_band{band}.img"), args.row, args.col
        )
        for key in ("rad_mult", "rad_add", "k1", "k2"):
            arrays[f"{key}_b{band}"] = np.float64(mtl[key][band])

    fill = (arrays["qa_pixel"] & 1) == 1
    if fill.all() or not fill.any():
        print("WARNING: window has no mix of fill and valid pixels")
    np.savez_compressed(OUTPUT, **arrays)
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
