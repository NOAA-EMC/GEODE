import numpy as np
import pytest
import xarray as xr

import geode
from geode.data.keys import LocationKey
from geode.data.manager import data_manager
from geode.data.manager.icechunk import DimensionSizeError
from geode.ingest.ingestors.bufr_tank import (
    _dimension_size,
    drop_index_coordinates,
    restore_declared_dimensions,
)

IntFill = np.int32(2147483647)
Start, End = "1970-01-01T00:00:00", "1970-01-01T01:00:00"

MAPPING = """
bufr:
  variables:
    cloudAmount:
      query: "*/ABSENT1{1-4}/ABSENT"
    cloudCover:
      query: "*/ABSENT1{1-4}/ABSENT"
    angle:
      query: "*/PIXELS{1-3}/GMIANG{1-2}/SAZA"
    pressure:
      query: "*/PRES"
encoder:
  dimensions:
    - name: CloudLayer
      path: "*/ABSENT1{1-4}"
    - name: Pixel
      path: "*/PIXELS{1-3}"
    - name: Angle
      path: "*/PIXELS{1-3}/GMIANG{1-2}"
  variables:
    - name: "ObsValue/cloudAmount"
      source: variables/cloudAmount
    - name: "ObsValue/cloudCover"
      source: variables/cloudCover
    - name: "MetaData/angle"
      source: variables/angle
    - name: "ObsValue/pressure"
      source: variables/pressure
"""


def _tree(offset, layers, size=2):
    """Rows with a CloudLayer dimension, as a capped mapping decodes them."""
    rows = np.arange(offset, offset + size)
    meta = xr.Dataset(
        {
            "dateTime": (LocationKey, rows.astype("datetime64[s]")),
            "latitude": (LocationKey, np.zeros(size)),
            "longitude": (LocationKey, np.zeros(size)),
        }
    )
    obs = xr.Dataset(
        {"cloudHeight": ((LocationKey, "CloudLayer"), np.ones((size, layers)))}
    )
    return xr.DataTree.from_dict(
        {
            "/": xr.Dataset(coords={LocationKey: np.arange(size)}),
            "/MetaData": meta,
            "/ObsValue": obs,
        }
    )


def test_dimension_size_comes_from_the_filter():
    assert _dimension_size("*/CLDSQ1{1-14}") == 14
    assert _dimension_size("*/PIXELS{1-3}/GMIANG{1-2}") == 2
    assert _dimension_size("*/CLDSQ1") == 1


def test_dimensions_left_out_are_restored_at_their_declared_size(tmp_path):
    mapping = tmp_path / "b000_xx100.yaml"
    mapping.write_text(MAPPING)
    amount = xr.DataArray(np.full(3, IntFill), dims=LocationKey)
    amount.encoding["_FillValue"] = IntFill
    tree = xr.DataTree.from_dict(
        {
            "/": xr.Dataset(coords={LocationKey: np.arange(3)}),
            "/ObsValue": xr.Dataset(
                {
                    "cloudAmount": amount,
                    "cloudCover": (LocationKey, np.full(3, np.nan)),
                    "pressure": (LocationKey, np.ones(3)),
                }
            ),
            "/MetaData": xr.Dataset({"angle": (LocationKey, np.full(3, np.nan))}),
        }
    )

    restored = restore_declared_dimensions(tree, str(mapping))

    amount = restored["ObsValue/cloudAmount"]
    assert amount.dims == (LocationKey, "CloudLayer")
    assert amount.shape == (3, 4)
    assert (amount.values == IntFill).all()
    assert amount.encoding["_FillValue"] == IntFill
    assert np.isnan(restored["ObsValue/cloudCover"].values).all()
    assert restored["MetaData/angle"].dims == (LocationKey, "Pixel", "Angle")
    assert restored["MetaData/angle"].shape == (3, 3, 2)
    assert restored["ObsValue/pressure"].dims == (LocationKey,)


def test_a_file_without_a_sequence_appends_to_one_that_has_it(
    use_empty_data_lake, tmp_path
):
    mapping = tmp_path / "b000_xx000.yaml"
    mapping.write_text(
        MAPPING.replace("cloudAmount", "cloudHeight").replace("ABSENT1", "CLDSQ1")
    )
    data_manager.put("clouds", _tree(0, layers=4))
    without = _tree(10, layers=1)
    obs = without["ObsValue"].to_dataset()
    without["ObsValue"] = xr.DataTree(
        obs.assign(cloudHeight=(LocationKey, np.full(2, np.nan)))
    )

    data_manager.put("clouds", restore_declared_dimensions(without, str(mapping)))

    stored = geode.get("clouds", Start, End)["ObsValue"]["cloudHeight"]
    assert stored.shape == (4, 4)
    assert np.isnan(stored.values[2:]).all()


def test_other_dimension_sizes_are_rejected(use_empty_data_lake):
    data_manager.put("clouds", _tree(0, layers=3))

    with pytest.raises(
        DimensionSizeError, match="'CloudLayer' of 'ObsValue/cloudHeight'"
    ):
        data_manager.put("clouds", _tree(10, layers=4))

    assert geode.get("clouds", Start, End)["ObsValue"].sizes[LocationKey] == 2


def test_index_coordinates_are_dropped(tmp_path):
    mapping = tmp_path / "b021_xx206.yaml"
    mapping.write_text(
        """
bufr:
  variables: {}
encoder:
  dimensions:
    - name: Channel
      source: variables/channel
      path: "*/CRCHNM"
    - name: CloudLayer
      path: "*/CLDSQ1{1-14}"
  variables: []
"""
    )
    tree = xr.DataTree.from_dict(
        {
            "/": xr.Dataset(
                coords={
                    LocationKey: np.arange(2),
                    "Channel": [19, 24],
                    "CloudLayer": np.zeros(14, dtype=int),
                }
            ),
        }
    )

    dropped = drop_index_coordinates(tree, str(mapping))

    assert "Channel" in dropped.to_dataset().variables
    assert "CloudLayer" not in dropped.to_dataset().variables


def test_a_dimension_shorter_than_declared_is_padded(tmp_path):
    mapping = tmp_path / "b000_xx100.yaml"
    mapping.write_text(MAPPING)
    amount = xr.DataArray(
        np.array([[1], [IntFill]], dtype="int32"), dims=(LocationKey, "CloudLayer")
    )
    amount.encoding["_FillValue"] = IntFill
    tree = xr.DataTree.from_dict(
        {
            "/": xr.Dataset(coords={LocationKey: np.arange(2)}),
            "/ObsValue": xr.Dataset(
                {
                    "cloudAmount": amount,
                    "cloudCover": ((LocationKey, "CloudLayer"), [[0.5], [np.nan]]),
                }
            ),
        }
    )

    restored = restore_declared_dimensions(tree, str(mapping))

    padded = restored["ObsValue/cloudAmount"]
    assert padded.shape == (2, 4)
    assert padded.values[0, 0] == 1
    assert (padded.values[:, 1:] == IntFill).all()
    assert padded.encoding["_FillValue"] == IntFill
    cover = restored["ObsValue/cloudCover"].values
    assert cover[0, 0] == 0.5 and np.isnan(cover[:, 1:]).all()
