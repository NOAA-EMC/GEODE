import icechunk as ic
import numpy as np
import pytest
import xarray as xr

import geode
from geode.data.keys import LocationKey, SortedTimeKey, TimeIndexKey, TimeKey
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


def _assert_stored_index(data_type: str, expected_size: int) -> None:
    """Check the committed /Index is a sorted permutation of the stored records."""
    storage = ic.local_filesystem_storage(data_manager.get_file_path(data_type))
    session = ic.Repository.open(storage).readonly_session("main")
    stored = xr.open_datatree(session.store, engine="zarr", consolidated=False)

    times = stored[TimeKey].values
    sorted_times = stored[SortedTimeKey].values
    time_index = stored[TimeIndexKey].values

    assert times.size == expected_size
    assert np.array_equal(stored[LocationKey].values, np.arange(expected_size))
    assert np.all(sorted_times[:-1] <= sorted_times[1:])
    assert np.array_equal(np.sort(time_index), np.arange(expected_size))
    assert np.array_equal(times[time_index], sorted_times)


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

    _assert_stored_index("dt", 20)

    new_dt = geode.get("dt", "1970-01-01T00:00:00", "1970-01-01T00:00:20")
    assert new_dt.sizes[LocationKey] == 20
    assert np.array_equal(new_dt[LocationKey].values, np.arange(20))

    early = geode.get("dt", "1970-01-01T00:00:00", "1970-01-01T00:00:10")
    assert np.array_equal(early[LocationKey].values, np.arange(10, 20))


def test_put_append(use_empty_data_lake):
    data_manager.put("dt", _make_data(offset=0, size=10))
    data_manager.put("dt", _make_data(offset=10, size=10))

    _assert_stored_index("dt", 20)

    new_dt = geode.get("dt", "1970-01-01T00:00:00", "1970-01-01T00:00:20")
    assert new_dt.sizes[LocationKey] == 20
    assert np.array_equal(new_dt[LocationKey].values, np.arange(20))


def test_put_middle(use_empty_data_lake):
    data_manager.put("dt", _make_data(offset=0, size=10))
    data_manager.put("dt", _make_data(offset=20, size=10))
    data_manager.put("dt", _make_data(offset=10, size=10))

    _assert_stored_index("dt", 30)

    new_dt = geode.get("dt", "1970-01-01T00:00:00", "1970-01-01T00:00:30")
    assert new_dt.sizes[LocationKey] == 30
    assert np.array_equal(new_dt[LocationKey].values, np.arange(30))

    middle = geode.get("dt", "1970-01-01T00:00:10", "1970-01-01T00:00:20")
    assert np.array_equal(middle[LocationKey].values, np.arange(20, 30))


def test_put_overlapping_times(use_empty_data_lake):
    data_manager.put("dt", _make_data(offset=0, size=10))
    data_manager.put("dt", _make_data(offset=5, size=10))

    _assert_stored_index("dt", 20)

    # Stored entries stay ahead of new entries that share a timestamp.
    stored_index = data_manager._open_index("dt")
    tied = stored_index[TimeIndexKey.split("/")[1]].values[5:15]
    assert np.array_equal(tied, [5, 10, 6, 11, 7, 12, 8, 13, 9, 14])


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
