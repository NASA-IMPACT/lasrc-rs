"""Landsat brightness temperature against C LaSRC v3.5.1.0 output."""

from pathlib import Path

import numpy as np
import pytest
from lasrc.io.landsat import brightness_temperature
from lasrc.lasrc import encode_brightness_temperature

FIXTURE = Path(__file__).parent / "fixtures" / "landsat_thermal_window.npz"


@pytest.mark.parametrize("band", [10, 11])
def test_brightness_temperature_matches_c(band):
    data = np.load(FIXTURE)
    bt = brightness_temperature(
        data[f"b{band}"],
        float(data[f"rad_mult_b{band}"]),
        float(data[f"rad_add_b{band}"]),
        float(data[f"k1_b{band}"]),
        float(data[f"k2_b{band}"]),
    )
    encoded = encode_brightness_temperature(bt, data["qa_pixel"])
    np.testing.assert_array_equal(encoded, data[f"c_bt_band{band}"])


def test_espa_output_names_landsat_bands(tmp_path):
    from lasrc.io.output import write_espa_output
    from lasrc.sensors import SENSORS
    from rasterio.transform import from_origin

    shape = (2, 2)
    result = {
        "sr_bands": [np.ones(shape, np.uint16) for _ in range(8)],
        "bt_bands": [np.ones(shape, np.uint16) for _ in range(2)],
        "aerosol": np.zeros(shape, np.int16),
        "qa": np.zeros(shape, np.uint8),
    }
    write_espa_output(
        tmp_path,
        result,
        SENSORS["LANDSAT_8"],
        crs="EPSG:32633",
        transform=from_origin(0, 0, 30, 30),
        product_id="P",
    )
    names = {p.name for p in tmp_path.glob("*.img")}
    assert names == {
        *(f"P_sr_band{i}.img" for i in range(1, 8)),
        "P_toa_band9.img",
        "P_bt_band10.img",
        "P_bt_band11.img",
        "P_sr_aerosol.img",
        "P_sr_aerosol_qa.img",
    }
