import numpy as np
import xarray as xr

from geode.configs.geode_config import geode_config
from geode.data.keys import LocationKey, SortedTimeKey, TimeIndexKey, TimeKey


def update_index(data_tree: xr.DataTree) -> xr.DataTree:
    Index, TimeIndex = TimeIndexKey.split("/")
    SortedTime = SortedTimeKey.split("/")[1]

    # Create the new time indices
    time_indices = xr.Dataset(
        {
            SortedTime: ([LocationKey], data_tree[TimeKey].values),
            TimeIndex: ([LocationKey], np.arange(data_tree.sizes[LocationKey])),
        }
    )

    time_indices = time_indices.sortby(SortedTime)

    # Store Location only at the root so there is no child array to append.
    data_tree[Index] = time_indices

    return data_tree
