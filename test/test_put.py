import numpy as np
import pytest
import xarray as xr

import geode
from geode.data.keys import LocationKey, TimeIndexKey
from geode.data.manager import data_manager


def _make_data(offset: int, size: int = 10) -> xr.DataTree:
    times = np.arange(offset, offset + size).astype("datetime64[s]")

    latitudes = np.zeros_like(times, dtype=float)
    longitudes = np.arange(times.size, dtype=float)

    return xr.DataTree.from_dict(
        {
            "/": xr.Dataset(
                coords={LocationKey: np.arange(times.size)},
            ),
            "/MetaData": xr.Dataset(
                {
                    "dateTime": (LocationKey, times.ravel().astype("datetime64[s]")),
                    "latitude": (
                        LocationKey,
                        latitudes.ravel(),
                        {"units": "degrees_north"},
                    ),
                    "longitude": (
                        LocationKey,
                        longitudes.ravel(),
                        {"units": "degrees_east"},
                    ),
                }
            ),
            "/ObsValue": xr.Dataset(
                {
                    "temperature": (
                        LocationKey,
                        280.0 + 0.1 * latitudes.ravel() + 0.1 * longitudes.ravel(),
                        {"units": "K"},
                    )
                }
            ),
        }
    )

# def test_put(use_data_lake):
#     """Keep the root coordinate and time index consistent across an append."""
#     globe = geode.get("globe", "2021-07-30T00:00:00", "2021-07-31T22:59:00")
#     original_size = globe.sizes[LocationKey]
    
#     data_manager.put("globe", globe)

#     globe = geode.get("globe", "2021-07-30T00:00:00", "2021-07-31T22:59:00")
#     assert globe.sizes[LocationKey] == original_size * 2

#     assert np.array_equal(globe[LocationKey].values, np.arange(original_size * 2))
    
#     Index = TimeIndexKey.split("/")[0]
#     assert LocationKey not in globe[Index].to_dataset(inherit=False)
#     index_with_coords = globe[Index].to_dataset(inherit="all_coords")
#     xr.testing.assert_identical(index_with_coords[LocationKey], globe[LocationKey])


def test_put_prepend(use_empty_data_lake):
    data_manager.put("dt", _make_data(offset=10, size=10))
    data_manager.put("dt", _make_data(offset=0, size=10))

    new_dt = geode.get("dt", "1970-01-01T00:00:00", "1970-01-01T00:00:20")
    assert new_dt.sizes[LocationKey] == 20
    assert np.array_equal(new_dt[LocationKey].values, np.arange(20))

def test_put_append(use_empty_data_lake):
    data_manager.put("dt", _make_data(offset=0, size=10))
    data_manager.put("dt", _make_data(offset=10, size=10))

    new_dt = geode.get("dt", "1970-01-01T00:00:00", "1970-01-01T00:00:20")
    assert new_dt.sizes[LocationKey] == 20
    assert np.array_equal(new_dt[LocationKey].values, np.arange(20))

def test_put_middle(use_empty_data_lake):
    data_manager.put("dt", _make_data(offset=0, size=10))
    data_manager.put("dt", _make_data(offset=20, size=10))
    data_manager.put("dt", _make_data(offset=10, size=10))

    new_dt = geode.get("dt", "1970-01-01T00:00:00", "1970-01-01T00:00:30")
    assert new_dt.sizes[LocationKey] == 30
    assert np.array_equal(new_dt[LocationKey].values, np.arange(30))

if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
