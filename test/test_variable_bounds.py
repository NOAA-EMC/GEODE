"""Unit tests for VariableBoundsFilter."""

import numpy as np
import pytest
import xarray as xr

from geode.data.filter.base import ValidationError
from geode.data.filter.variable_bounds import VariableBoundsFilter
from geode.data.keys import IsSortedFlag, LocationKey


def _make_datatree(*, is_sorted: bool = True) -> xr.DataTree:
    obs_ds = xr.Dataset(
        {
            "airTemperature": (
                LocationKey,
                np.array([295.0, 300.0, 305.0, np.nan, 310.0]),
            ),
        }
    )
    qc_ds = xr.Dataset(
        {
            "stationPressure": (LocationKey, np.array([0, 0, 1, 0, 0])),
        }
    )
    err_ds = xr.Dataset(
        {
            "brightnessTemperature": (
                LocationKey,
                np.array([0.5, 0.1, 0.8, 0.5, 1.5]),
            ),
        }
    )
    static_ds = xr.Dataset({"version": xr.DataArray(1)})

    dt = xr.DataTree.from_dict(
        {
            "ObsValue": obs_ds,
            "EffectiveQC": qc_ds,
            "EffectiveError": err_ds,
            "MetaDataStatic": static_ds,
        }
    )
    dt.attrs[IsSortedFlag] = is_sorted
    return dt


def test_variable_bounds_single_conditions() -> None:
    dt = _make_datatree(is_sorted=True)

    # ObsValue/airTemperature >= 300
    out_temp = VariableBoundsFilter(
        {"variable": "ObsValue/airTemperature", "ge": 300.0}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_temp["ObsValue/airTemperature"].values, np.array([300.0, 305.0, 310.0])
    )
    assert out_temp.attrs[IsSortedFlag] is True
    assert int(out_temp["MetaDataStatic"]["version"].values) == 1

    # EffectiveQC/stationPressure == 0
    out_qc = VariableBoundsFilter(
        {"variable": "EffectiveQC/stationPressure", "eq": 0}
    ).apply(dt)
    assert out_qc["EffectiveQC/stationPressure"].sizes[LocationKey] == 4

    # EffectiveError/brightnessTemperature between 0.1 and 1.0 (min/max style)
    out_err = VariableBoundsFilter(
        {"variable": "EffectiveError/brightnessTemperature", "min": 0.1, "max": 1.0}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_err["EffectiveError/brightnessTemperature"].values,
        np.array([0.5, 0.1, 0.8, 0.5]),
    )


def test_variable_bounds_chained_conditions() -> None:
    dt = _make_datatree(is_sorted=False)

    filt = VariableBoundsFilter(
        {
            "conditions": [
                {"variable": "ObsValue/airTemperature", "ge": 300.0},
                {"variable": "EffectiveQC/stationPressure", "eq": 0},
                {
                    "variable": "EffectiveError/brightnessTemperature",
                    "between": [0.1, 1.0],
                },
            ]
        }
    )
    out = filt.apply(dt)

    # Only index 1 satisfies all three: temp=300.0, qc=0, err=0.1
    np.testing.assert_array_equal(
        out["ObsValue/airTemperature"].values, np.array([300.0])
    )
    assert out.attrs[IsSortedFlag] is False


def test_variable_bounds_inclusive_modes() -> None:
    dt = _make_datatree()
    out = VariableBoundsFilter(
        {
            "variable": "EffectiveError/brightnessTemperature",
            "min": 0.1,
            "max": 1.0,
            "inclusive": "neither",
        }
    ).apply(dt)
    np.testing.assert_array_equal(
        out["EffectiveError/brightnessTemperature"].values, np.array([0.5, 0.8, 0.5])
    )


@pytest.mark.parametrize(
    "bad_cfg",
    [
        {},
        {"variable": "ObsValue/airTemperature"},
        {"variable": "", "ge": 300},
        {"variable": "ObsValue/airTemperature", "unknown_op": 1},
        {"variable": "ObsValue/airTemperature", "min": 10, "max": 5},
        {"variable": "ObsValue/airTemperature", "between": [10, 5]},
        {"variable": "ObsValue/airTemperature", "between": [1]},
        {"variable": "ObsValue/airTemperature", "between": [0, 1], "inclusive": "all"},
        {"variable": "ObsValue/airTemperature", "isin": []},
        {"conditions": []},
        {"conditions": [{"variable": "ObsValue/airTemperature", "ge": 300}], "eq": 1},
    ],
)
def test_variable_bounds_validation_errors(bad_cfg: dict) -> None:
    with pytest.raises(ValidationError):
        VariableBoundsFilter(bad_cfg)
