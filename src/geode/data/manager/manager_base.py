from dataclasses import dataclass
import os
from datetime import datetime
from typing import Any

import numpy as np
import xarray as xr

from geode.configs.geode_config import geode_config
from geode.data.keys import LocationKey, SortedTimeKey, TimeIndexKey
from geode.data.index import update_index


@dataclass
class _IndexData:
    min_time: datetime
    max_time: datetime
    max_index: int


class DataManager:
    def __init__(self):
        self.config = geode_config.data_lake

    def list_data_types(self) -> list[str]:
        raise NotImplementedError("This method should be implemented by subclasses.")

    def get_file_path(
        self,
        data_type: str,
        sub_type: str | None = None,
        timestamp: datetime | None = None,
    ) -> str:
        raise NotImplementedError("This method should be implemented by subclasses.")

    def put(
        self,
        data_type: str,
        data_tree: xr.DataTree,
        sub_type: str | None = None,
    ) -> None:
        data_tree = self._refresh_indices(data_type, data_tree, sub_type)
        self._put(data_type, data_tree, sub_type)

    def get(
        self,
        data_type: str,
        start_time: datetime,
        end_time: datetime,
        filters: list[dict[str, Any]] | None = None,
    ) -> xr.DataTree:
        raise NotImplementedError("This method should be implemented by subclasses.")

    def _put(
        self,
        data_type: str,
        data_tree: xr.DataTree,
        sub_type: str | None = None,
    ) -> None:
        raise NotImplementedError("This method should be implemented by subclasses.")

    def _replace_last_elements(
        self,
        data_type: str,
        data_set: xr.Dataset,
        group: str,
        sub_type: str | None = None,
    ) -> None:
        raise NotImplementedError("This method should be implemented by subclasses.")
    
    def _idx_data(
        self,
        data_type: str,
        sub_type: str | None = None,
        sorted_ref: str = SortedTimeKey,
    ) -> _IndexData:
        raise NotImplementedError("This method should be implemented by subclasses.")

    def _refresh_indices(
        self,
        data_type: str,
        data_tree: xr.DataTree,
        sub_type: str | None = None,
    ) -> xr.DataTree:
        
        # Nothing to do
        if data_tree.sizes[LocationKey] == 0:
            return data_tree

        Index, TimeIndex = TimeIndexKey.split("/")
        SortedTime = SortedTimeKey.split("/")[1]

        data_tree = update_index(data_tree)

        if not os.path.exists(self.get_file_path(data_type, sub_type=sub_type)):
            return data_tree

        orig_idx_data = self._idx_data(data_type, sub_type=sub_type)
        offset = orig_idx_data.max_index + 1

        data_tree.coords[LocationKey] = data_tree[LocationKey].values + offset

        new_indices = data_tree[Index].to_dataset()
        new_indices[TimeIndex] = new_indices[TimeIndex] + offset

        new_min = new_indices[SortedTime].isel({LocationKey: 0}).values
        new_max = new_indices[SortedTime].isel({LocationKey: -1}).values

       # Most common path; new data comes after the existing data with no overlap.
        if new_min > orig_idx_data.max_time:
            data_tree[Index] = new_indices
            return data_tree

        name = f"{data_type}_{sub_type}" if sub_type else data_type
        original_indices = self.get(
            data_type=name,
            start_time=new_min,
            end_time=new_max + np.timedelta64(1, "us"),
            filters=[{"variables": [TimeIndexKey, SortedTimeKey]}],
        )

        index_node = original_indices[Index]
        original_indices = index_node.to_dataset(inherit=False).assign_coords(
            {LocationKey: original_indices[LocationKey]}
        )

        combined_indices = xr.concat(
            [original_indices, new_indices], dim=LocationKey
        )
        combined_indices = combined_indices.sortby(SortedTime)
        combined_indices[LocationKey] = np.arange(combined_indices[LocationKey].min(),
                                                  combined_indices[LocationKey].max() + 1)

        self._replace_last_elements(
            data_type=data_type,
            data_set=combined_indices.isel({LocationKey: slice(0, original_indices.sizes[LocationKey])}),
            group=Index,
            sub_type=sub_type,
        )

        new_indices = combined_indices.isel({LocationKey: slice(original_indices.sizes[LocationKey], None)})
        new_locations = new_indices[LocationKey].values

        # Promote the location coordinate to the root, drop it from the Index node.
        root_ds = data_tree.to_dataset(inherit=False).assign_coords({LocationKey: new_locations})
        data_tree.dataset = root_ds
        data_tree[Index] = xr.DataTree(new_indices.drop_vars(LocationKey))

        return data_tree
