from importlib.resources import files

import numpy as np
import pytest
import xarray as xr

import geode
import geode.data.filter


def test_get(use_data_lake):
    result = geode.get("globe", "2021-07-31T22:44:00", "2021-07-31T22:44:42")

    assert result is not None

    times = result["MetaData/dateTime"].values[:]

    assert len(times) > 0

    assert np.all(times >= np.datetime64("2021-07-31T22:44:00")) and np.all(
        times < np.datetime64("2021-07-31T22:44:42")
    )
    assert "Index" not in result.children


def test_get_time_bounds(use_data_lake):
    result = geode.get("stripe", "2021-07-31T22:44:00", "2021-07-31T22:45:00")

    times = result["MetaData/dateTime"].values[:]

    assert (np.min(times) == np.datetime64("2021-07-31T22:44:00")) and (
        np.max(times) == np.datetime64("2021-07-31T22:44:00")
    )

    result = geode.get("stripe", "2021-07-31T22:44:00", "2021-07-31T22:45:01")

    times = result["MetaData/dateTime"].values[:]

    assert (np.min(times) == np.datetime64("2021-07-31T22:44:00")) and (
        np.max(times) == np.datetime64("2021-07-31T22:45:00")
    )


def test_get_with_bounding_box(use_data_lake):
    min_lat = 30.0
    max_lat = 32.0
    min_lon = -180.0
    max_lon = 180.0

    result = geode.get(
        "globe",
        "2021-07-31T22:44:00",
        "2021-07-31T22:44:42",
        filters=[
            {
                "bounding_box": {
                    "min_lat": min_lat,
                    "max_lat": max_lat,
                    "min_lon": min_lon,
                    "max_lon": max_lon,
                }
            }
        ],
    )

    assert result is not None

    lats = result["MetaData/latitude"].values[:]
    lons = result["MetaData/longitude"].values[:]

    assert len(lats) > 0
    assert len(lons) > 0

    assert np.all(lats >= min_lat) and np.all(lats <= max_lat)
    assert np.all(lons >= min_lon) and np.all(lons <= max_lon)


def test_get_with_geojson(use_data_lake):
    geojson = {
        "type": "Polygon",
        "coordinates": [
            [
                [-180.0, 30.0],
                [-180.0, 32.0],
                [180.0, 32.0],
                [180.0, 30.0],
                [-180.0, 30.0],
            ]
        ],
    }

    result = geode.get(
        "globe",
        "2021-07-31T22:44:00",
        "2021-07-31T22:44:42",
        filters=[{"geojson": geojson}],
    )

    assert result is not None

    lats = result["MetaData/latitude"].values[:]
    lons = result["MetaData/longitude"].values[:]

    assert len(lats) > 0
    assert len(lons) > 0

    assert np.all(lats >= 30.0) and np.all(lats <= 32.0)
    assert np.all(lons >= -180.0) and np.all(lons <= 180.0)


def test_get_with_geojson_path(use_data_lake):
    geojson_path = (
        files(geode.data.filter) / "regions" / "central_pacific_basin.geojson"
    )

    result = geode.get(
        "globe",
        "2021-07-30T00:00:00",
        "2021-07-31T23:59:59",
        filters=[{"geojson": str(geojson_path)}],
    )

    assert result is not None

    lats = result["MetaData/latitude"].values[:]
    lons = result["MetaData/longitude"].values[:]

    assert len(lats) > 0
    assert len(lons) > 0

    assert np.all(lats >= 0.0) and np.all(lats <= 40.0)
    assert np.all(lons >= -180.0) and np.all(lons <= -140.0)


def test_get_region(use_data_lake):

    result = geode.get(
        "globe",
        "2021-07-30T00:00:00",
        "2021-07-31T23:59:59",
        filters=[{"region": "central_pacific_basin"}],
    )

    assert result is not None

    lats = result["MetaData/latitude"].values[:]
    lons = result["MetaData/longitude"].values[:]

    assert len(lats) > 0
    assert len(lons) > 0

    assert np.all(lats >= 0.0) and np.all(lats <= 40.0)
    assert np.all(lons >= -180.0) and np.all(lons <= -140.0)


def test_get_region_w_border(use_data_lake):

    result = geode.get(
        "globe",
        "2021-07-30T00:00:00",
        "2021-07-31T23:59:59",
        filters=[
            {"region": {"name": "central_pacific_basin", "border_width": 180}}
        ],  # huge border
    )

    assert result is not None

    lats = result["MetaData/latitude"].values[:]
    lons = result["MetaData/longitude"].values[:]

    assert len(lats) > 0
    assert len(lons) > 0

    # make sure we captured something outside the original region
    assert np.any(lons >= -75.0)


def test_get_combined(use_data_lake):
    result = geode.get(
        "globe",
        "2021-07-30T00:00:00",
        "2021-07-31T23:59:59",
        filters=[
            {"region": "central_pacific_basin"},
            {
                "bounding_box": {
                    "min_lat": -90.0,
                    "max_lat": -60.0,
                    "min_lon": -180.0,
                    "max_lon": -75.0,
                }
            },
        ],
    )

    assert result is not None

    lats = result["MetaData/latitude"].values[:]
    lons = result["MetaData/longitude"].values[:]

    assert len(lats) > 0
    assert len(lons) > 0

    in_region = (lats >= 0.0) & (lats <= 40.0) & (lons <= -140.0)
    in_box = (lats >= -90.0) & (lats <= -60.0) & (lons <= -75.0)
    assert np.all(in_region | in_box)
    assert np.any(in_region) and np.any(in_box)


def test_get_w_channels(use_data_lake):

    result = geode.get(
        "globe",
        "2021-07-30T00:00:00",
        "2021-07-31T23:59:59",
        filters=[{"channels": [1, 2]}],
    )

    assert result is not None

    channels = result["Channel"].values[:]
    np.testing.assert_array_equal(channels, [1, 2])
    assert result["ObsValue/brightnessTemperature"].sizes["Channel"] == 2

    # Test when no Channels coordinate in data
    with pytest.warns(Warning):
        result = geode.get(
            "stripe",
            "2021-07-30T00:00:00",
            "2021-07-31T23:59:59",
            filters=[{"channels": [1, 2]}],
        )

    assert result is not None
    assert len(result["ObsValue/temperature"]) > 0


def test_get_w_vars(use_data_lake):

    result = geode.get(
        "globe",
        "2021-07-30T00:00:00",
        "2021-07-31T23:59:59",
        filters=[{"variables": ["ObsValue/brightnessTemperature"]}],
    )

    assert result is not None

    assert set(result["/"].coords) == {"Location", "Channel"}
    assert set(result["ObsValue"].data_vars) == {"brightnessTemperature"}
    assert set(result["MetaData"].data_vars) == {
        "dateTime",
        "latitude",
        "longitude",
    }


def test_get_periodic(use_data_lake):
    """Periodic windows include both their start and end timestamps."""
    period_hours = 3
    window_hours = 1

    result = geode.get(
        "stripe",
        "2021-07-30T00:00:00",
        "2021-07-31T23:59:59",
        filters=[{"periodic": {"period": period_hours, "window": window_hours}}],
    )

    unfiltered = geode.get(
        "stripe",
        "2021-07-30T00:00:00",
        "2021-07-31T23:59:59",
    )

    times = unfiltered["MetaData/dateTime"].values
    assert times.size > 0
    offsets = times - times[0]
    expected_times = times[
        offsets % np.timedelta64(period_hours, "h") <= np.timedelta64(window_hours, "h")
    ]
    np.testing.assert_array_equal(
        result["MetaData/dateTime"].values,
        expected_times,
    )


def test_get_preserves_integer_dtypes(use_empty_data_lake):
    from geode.data.manager import data_manager

    times = np.array(
        [
            "2021-07-31T22:44:00",
            "2021-07-31T22:44:30",
        ],
        dtype="datetime64[s]",
    )

    station_id = np.array([101, 2147483647], dtype=np.int32)
    temperature = np.array([12.5, 13.5], dtype=np.float32)

    station_id_var = xr.DataArray(
        station_id,
        dims=("Location",),
        attrs={"long_name": "Station identifier"},
    )
    station_id_var.encoding["_FillValue"] = np.int32(2147483647)

    datatree = xr.DataTree.from_dict(
        {
            "/": xr.Dataset(coords={"Location": np.arange(2, dtype=np.int32)}),
            "/MetaData": xr.Dataset(
                {
                    "dateTime": ("Location", times),
                    "stationID": station_id_var,
                }
            ),
            "/ObsValue": xr.Dataset(
                {
                    "temperature": ("Location", temperature),
                }
            ),
        }
    )

    data_manager.put("dtype_test", datatree)

    result = geode.get(
        "dtype_test",
        "2021-07-31T22:44:00",
        "2021-07-31T22:45:00",
    )

    assert result["MetaData/stationID"].dtype == np.dtype("int32")
    assert result["ObsValue/temperature"].dtype == np.dtype("float32")
    assert result["MetaData/dateTime"].dtype == np.dtype("datetime64[ns]")
    assert result["MetaData/stationID"].values[1] == 2147483647


def test_get_receipt_time(use_empty_data_lake):
    from geode.data.manager import data_manager

    def make_batch(times, received, temperature):
        size = len(times)
        return xr.DataTree.from_dict(
            {
                "/": xr.Dataset(coords={"Location": np.arange(size)}),
                "/MetaData": xr.Dataset(
                    {
                        "dateTime": (
                            "Location",
                            np.array(times, dtype="datetime64[s]"),
                        ),
                        "receiptTime": (
                            "Location",
                            np.full(size, np.datetime64(received, "s")),
                        ),
                    }
                ),
                "/ObsValue": xr.Dataset(
                    {"temperature": ("Location", np.full(size, temperature))}
                ),
            }
        )

    # Observation times interleave so both batches fall in the same time window.
    data_manager.put(
        "receipt_test",
        make_batch(
            ["2021-07-31T22:00:00", "2021-07-31T22:20:00", "2021-07-31T22:40:00"],
            "2021-07-31T23:00:00",
            1.0,
        ),
    )
    data_manager.put(
        "receipt_test",
        make_batch(
            ["2021-07-31T22:10:00", "2021-07-31T22:30:00"],
            "2021-07-31T23:30:00",
            2.0,
        ),
    )
    # A backfilled batch received before the earlier batches, so receipt times
    # are not sorted in storage or in the time-ordered result.
    data_manager.put(
        "receipt_test",
        make_batch(
            ["2021-07-31T22:05:00", "2021-07-31T22:50:00"],
            "2021-07-31T22:50:00",
            3.0,
        ),
    )

    unfiltered = geode.get("receipt_test", "2021-07-31T22:00:00", "2021-07-31T23:00:00")
    assert unfiltered.sizes["Location"] == 7
    np.testing.assert_array_equal(
        np.sort(unfiltered["MetaData/receiptTime"].values),
        np.array(
            ["2021-07-31T22:50:00"] * 2
            + ["2021-07-31T23:00:00"] * 3
            + ["2021-07-31T23:30:00"] * 2,
            dtype="datetime64[ns]",
        ),
    )

    result = geode.get(
        "receipt_test",
        "2021-07-31T22:00:00",
        "2021-07-31T23:00:00",
        filters=[
            {
                "receipt_time": {
                    "start_time": np.datetime64("2021-07-31T23:15:00"),
                    "end_time": np.datetime64("2021-07-31T23:45:00"),
                }
            }
        ],
    )

    np.testing.assert_array_equal(
        result["MetaData/dateTime"].values,
        np.array(
            ["2021-07-31T22:10:00", "2021-07-31T22:30:00"], dtype="datetime64[us]"
        ),
    )
    np.testing.assert_array_equal(result["ObsValue/temperature"].values, [2.0, 2.0])
    assert np.all(
        result["MetaData/receiptTime"].values == np.datetime64("2021-07-31T23:30:00")
    )
    assert "Index" not in result.children

    # The receipt window is end-exclusive: records received exactly at
    # end_time (23:30) are excluded.
    result = geode.get(
        "receipt_test",
        "2021-07-31T22:00:00",
        "2021-07-31T23:00:00",
        filters=[
            {
                "receipt_time": {
                    "start_time": np.datetime64("2021-07-31T22:50:00"),
                    "end_time": np.datetime64("2021-07-31T23:30:00"),
                }
            }
        ],
    )

    order = np.argsort(result["MetaData/dateTime"].values)
    np.testing.assert_array_equal(
        result["MetaData/dateTime"].values[order],
        np.array(
            [
                "2021-07-31T22:00:00",
                "2021-07-31T22:05:00",
                "2021-07-31T22:20:00",
                "2021-07-31T22:40:00",
                "2021-07-31T22:50:00",
            ],
            dtype="datetime64[ns]",
        ),
    )
    np.testing.assert_array_equal(
        result["ObsValue/temperature"].values[order], [1.0, 3.0, 1.0, 1.0, 3.0]
    )


def test_get_preserves_millisecond_times(use_empty_data_lake):
    from geode.data.manager import data_manager

    def make_batch(times):
        times = np.array(times)
        return xr.DataTree.from_dict(
            {
                "/": xr.Dataset(coords={"Location": np.arange(len(times))}),
                "/MetaData": xr.Dataset({"dateTime": ("Location", times)}),
                "/ObsValue": xr.Dataset(
                    {"temperature": ("Location", np.ones(len(times)))}
                ),
            }
        )

    # The first batch is whole seconds, so the append needs finer units than
    # xarray would infer from it.
    first = np.array(
        ["2021-07-31T22:44:00.000", "2021-07-31T22:44:01.000"], dtype="datetime64[ms]"
    )
    second = np.array(
        ["2021-07-31T22:44:00.050", "2021-07-31T22:44:00.999"], dtype="datetime64[ms]"
    )
    data_manager.put("ms_test", make_batch(first))
    data_manager.put("ms_test", make_batch(second))

    result = geode.get("ms_test", "2021-07-31T22:44:00", "2021-07-31T22:45:00")

    np.testing.assert_array_equal(
        np.sort(result["MetaData/dateTime"].values),
        np.sort(np.concatenate([first, second]).astype("datetime64[ns]")),
    )

    # Sub-millisecond times must fail loudly rather than be truncated.
    with pytest.raises(UserWarning, match="serialized faithfully"):
        data_manager.put(
            "ms_test",
            make_batch(
                np.array(["2021-07-31T22:44:30.000001"], dtype="datetime64[us]")
            ),
        )


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
