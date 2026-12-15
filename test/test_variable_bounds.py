"""Unit tests for VariableBoundsFilter."""

import numpy as np
import pytest
import xarray as xr

from geode.data.filter.base import ValidationError
from geode.data.filter.variable_bounds import VariableBoundsFilter
from geode.data.keys import LocationKey


def _make_datatree() -> xr.DataTree:
    obs_ds = xr.Dataset(
        {
            "airTemperature": (
                LocationKey,
                np.array([295.0, 300.0, 305.0, np.nan, 310.0]),
            ),
            "brightnessTemperature": (
                (LocationKey, "Channel"),
                np.array(
                    [
                        [180.0, 250.0],
                        [210.0, 260.0],
                        [240.0, 270.0],
                        [np.nan, 280.0],
                        [290.0, 295.0],
                    ]
                ),
            ),
        }
    )
    meta_ds = xr.Dataset(
        {
            "stationIdentification": (
                LocationKey,
                np.array(["72403", "72202", "WFF", "72403", "94299"]),
            ),
        }
    )
    qc_ds = xr.Dataset(
        {
            "stationPressure": (LocationKey, np.array([0, 0, 1, 0, 2])),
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

    return xr.DataTree.from_dict(
        {
            "ObsValue": obs_ds,
            "MetaData": meta_ds,
            "EffectiveQC": qc_ds,
            "EffectiveError": err_ds,
            "MetaDataStatic": static_ds,
        }
    )


def test_comparison_operators() -> None:
    dt = _make_datatree()

    # gt / ge / lt / le
    out_gt = VariableBoundsFilter(
        {"variable": "ObsValue/airTemperature", "gt": 300.0}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_gt["ObsValue/airTemperature"].values, [305.0, 310.0]
    )

    out_ge = VariableBoundsFilter(
        {"variable": "ObsValue/airTemperature", "ge": 300.0}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_ge["ObsValue/airTemperature"].values, [300.0, 305.0, 310.0]
    )

    out_lt = VariableBoundsFilter(
        {"variable": "ObsValue/airTemperature", "lt": 305.0}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_lt["ObsValue/airTemperature"].values, [295.0, 300.0]
    )

    out_le = VariableBoundsFilter(
        {"variable": "ObsValue/airTemperature", "le": 305.0}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_le["ObsValue/airTemperature"].values, [295.0, 300.0, 305.0]
    )

    # eq / ne (ne drops NaN on floats)
    out_eq = VariableBoundsFilter(
        {"variable": "EffectiveQC/stationPressure", "eq": 0}
    ).apply(dt)
    assert out_eq["EffectiveQC/stationPressure"].sizes[LocationKey] == 3

    out_ne = VariableBoundsFilter(
        {"variable": "ObsValue/airTemperature", "ne": 300.0}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_ne["ObsValue/airTemperature"].values, [295.0, 305.0, 310.0]
    )

    # Metadata/static group preserved
    assert int(out_ge["MetaDataStatic"]["version"].values) == 1


def test_is_in_and_not_in() -> None:
    dt = _make_datatree()

    # String station IDs: is_in
    out_in = VariableBoundsFilter(
        {"variable": "MetaData/stationIdentification", "is_in": ["72403", "WFF"]}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_in["MetaData/stationIdentification"].values,
        np.array(["72403", "WFF", "72403"]),
    )

    # String station IDs: not_in
    out_not_in = VariableBoundsFilter(
        {"variable": "MetaData/stationIdentification", "not_in": ["72403", "WFF"]}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_not_in["MetaData/stationIdentification"].values,
        np.array(["72202", "94299"]),
    )

    # Numeric not_in (also excludes NaN)
    out_float = VariableBoundsFilter(
        {"variable": "ObsValue/airTemperature", "not_in": [295.0, 310.0]}
    ).apply(dt)
    np.testing.assert_array_equal(
        out_float["ObsValue/airTemperature"].values,
        np.array([300.0, 305.0]),
    )

    # Integer is_in
    out_qc = VariableBoundsFilter(
        {"variable": "EffectiveQC/stationPressure", "is_in": [1, 2]}
    ).apply(dt)
    np.testing.assert_array_equal(out_qc["EffectiveQC/stationPressure"].values, [1, 2])


@pytest.mark.parametrize(
    ("inclusive", "expected"),
    [
        ("both", [0.5, 0.1, 0.8, 0.5]),
        ("left", [0.5, 0.1, 0.8, 0.5]),
        ("right", [0.5, 0.8, 0.5]),
        ("neither", [0.5, 0.8, 0.5]),
    ],
)
def test_between_and_inclusive_modes(inclusive: str, expected: list[float]) -> None:
    dt = _make_datatree()
    out = VariableBoundsFilter(
        {
            "variable": "EffectiveError/brightnessTemperature",
            "between": [0.1, 1.0],
            "inclusive": inclusive,
        }
    ).apply(dt)
    np.testing.assert_array_equal(
        out["EffectiveError/brightnessTemperature"].values, np.array(expected)
    )


def test_2d_channel_filter() -> None:
    dt = _make_datatree()
    out = VariableBoundsFilter(
        {
            "variable": "ObsValue/brightnessTemperature",
            "channel": 0,
            "between": [200.0, 280.0],
        }
    ).apply(dt)
    # Channel 0 values are [180, 210, 240, nan, 290] -> keeps indices 1, 2
    np.testing.assert_array_equal(
        out["ObsValue/brightnessTemperature"].isel(Channel=0).values,
        np.array([210.0, 240.0]),
    )
    assert out["ObsValue/brightnessTemperature"].sizes["Channel"] == 2


def test_chained_conditions_and_empty_result() -> None:
    dt = _make_datatree()

    filt = VariableBoundsFilter(
        {
            "conditions": [
                {"variable": "ObsValue/airTemperature", "ge": 300.0},
                {"variable": "EffectiveQC/stationPressure", "eq": 0},
                {"variable": "MetaData/stationIdentification", "not_in": ["72403"]},
            ]
        }
    )
    out = filt.apply(dt)
    np.testing.assert_array_equal(out["ObsValue/airTemperature"].values, [300.0])

    # No matching observations
    empty = VariableBoundsFilter(
        {"variable": "MetaData/stationIdentification", "eq": "NON_EXISTENT"}
    ).apply(dt)
    assert empty["ObsValue/airTemperature"].sizes[LocationKey] == 0


def test_channel_error_on_1d_variable() -> None:
    dt = _make_datatree()
    with pytest.raises(ValueError, match="no 'Channel' dimension"):
        VariableBoundsFilter(
            {"variable": "ObsValue/airTemperature", "channel": 0, "ge": 250.0}
        ).apply(dt)


@pytest.mark.parametrize(
    "bad_cfg",
    [
        {},
        {"variable": "ObsValue/airTemperature"},
        {"variable": "", "ge": 300},
        {"variable": "ObsValue/airTemperature", "unknown_op": 1},
        {"variable": "ObsValue/airTemperature", "min": 10, "max": 5},
        {"variable": "ObsValue/airTemperature", "min": 250, "max": "310"},
        {"variable": "ObsValue/airTemperature", "between": [250, "310"]},
        {"variable": "ObsValue/airTemperature", "between": [10, 5]},
        {"variable": "ObsValue/airTemperature", "between": [1]},
        {"variable": "ObsValue/airTemperature", "between": [0, 1], "inclusive": "all"},
        {"variable": "ObsValue/airTemperature", "is_in": []},
        {"variable": "ObsValue/airTemperature", "not_in": []},
        {"variable": "ObsValue/brightnessTemperature", "channel": "0", "ge": 200},
        {"variable": "ObsValue/brightnessTemperature", "channel": True, "ge": 200},
        {"conditions": []},
        {"conditions": [{"variable": "ObsValue/airTemperature", "ge": 300}], "eq": 1},
    ],
)
def test_variable_bounds_validation_errors(bad_cfg: dict) -> None:
    with pytest.raises(ValidationError):
        VariableBoundsFilter(bad_cfg)


def test_byte_string_normalization() -> None:
    dt = xr.DataTree.from_dict(
        {
            "MetaData": xr.Dataset(
                {
                    "stationIdentification": (
                        LocationKey,
                        np.array([b"72403", b"72202", b"WFF"], dtype="S5"),
                    )
                }
            )
        }
    )

    out_eq = VariableBoundsFilter(
        {"variable": "MetaData/stationIdentification", "eq": "72403"}
    ).apply(dt)
    assert out_eq["MetaData/stationIdentification"].sizes[LocationKey] == 1

    out_in = VariableBoundsFilter(
        {"variable": "MetaData/stationIdentification", "is_in": ["72403", "WFF"]}
    ).apply(dt)
    assert out_in["MetaData/stationIdentification"].sizes[LocationKey] == 2

    out_not_in = VariableBoundsFilter(
        {"variable": "MetaData/stationIdentification", "not_in": ["72403", "WFF"]}
    ).apply(dt)
    assert out_not_in["MetaData/stationIdentification"].sizes[LocationKey] == 1
