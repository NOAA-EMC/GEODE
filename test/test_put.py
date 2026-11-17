import numpy as np
import pytest
import xarray as xr

import geode
from geode.data.keys import LocationKey, TimeIndexKey
from geode.data.manager import data_manager


def test_put(use_data_lake):
    """Keep the root coordinate and time index consistent across an append."""
    globe = geode.get("globe", "2021-07-30T00:00:00", "2021-07-31T22:59:00")
    original_size = globe.sizes[LocationKey]
    index_group = TimeIndexKey.split("/")[0]

    assert LocationKey not in globe[index_group].to_dataset(inherit=False)
    data_manager.put("globe", globe)

    globe = geode.get("globe", "2021-07-30T00:00:00", "2021-07-31T22:59:00")
    assert globe.sizes[LocationKey] == original_size * 2

    assert np.array_equal(globe[LocationKey].values, np.arange(original_size * 2))
    assert LocationKey not in globe[index_group].to_dataset(inherit=False)
    index_with_coords = globe[index_group].to_dataset(inherit="all_coords")
    xr.testing.assert_identical(index_with_coords[LocationKey], globe[LocationKey])


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
