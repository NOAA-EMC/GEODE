from importlib.resources import files

import numpy as np
import pytest
import xarray as xr

import geode
from geode.data.manager import data_manager
from geode.data.keys import LocationKey, TimeIndexKey


def test_put(use_data_lake):
    globe = geode.get("globe", "2021-07-30T00:00:00", "2021-07-31T22:59:00")
    original_size = globe.sizes[LocationKey]

    data_manager.put("globe", globe) #append globe data again

    globe = geode.get("globe", "2021-07-30T00:00:00", "2021-07-31T22:59:00")
    assert globe.sizes[LocationKey] == original_size * 2

    assert np.array_equal(globe[LocationKey].values, np.arange(original_size * 2))


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
