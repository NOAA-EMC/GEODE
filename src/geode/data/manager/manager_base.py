import os
from datetime import datetime
from typing import Any

import numpy as np
import xarray as xr

from geode.configs.geode_config import geode_config
from geode.data.keys import (
    LocationKey,
    TimeKey,
    TimeIndexKey,
    SortedTimeKey,
    ReceiveTimeKey,
    ReceiveTimeIndexKey,
    SortedReceiveTimeKey,
)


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
        data_tree = self._update_indicies(data_type, data_tree, sub_type)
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
        data_type:str,
        data_set: xr.Dataset,
        sub_type: str | None = None,
    ) -> None:
        raise NotImplementedError("This method should be implemented by subclasses.")

    def _update_indicies(
        self,
        data_type: str,
        data_tree: xr.DataTree,
        sub_type: str | None = None,
    ) -> xr.DataTree:

        Index, TimeIndex = TimeIndexKey.split('/')
        SortedTime = SortedTimeKey.split('/')[1]

        # Create the new time indices
        time_indices = xr.Dataset(
            {SortedTime: ([LocationKey], data_tree[TimeKey].values),
             TimeIndex: ([LocationKey], np.arange(data_tree.sizes[LocationKey]))},
            # coords=xr.Coordinates(
            #     {LocationKey: np.arange(data_tree.sizes[LocationKey])},
            #     indexes={},
            # ),
        )

        time_indices = time_indices.sortby(SortedTime)
        data_tree[Index] = time_indices
        
        if not os.path.exists(self.get_file_path(data_type, sub_type=sub_type)):
            return data_tree

        # Get the original indices from the data lake within the time range of the new indices
        original_time_indices = self.get(
            data_type=data_type,
            start_time=time_indices[SortedTime].values[0],
            end_time=time_indices[SortedTime].values[-1] + np.timedelta64(1, 'us'),
            filters=[{"variables": [TimeIndexKey, SortedTimeKey]}]
        )

        # Don't waste time if there are no original time indices to consider
        if original_time_indices.sizes[LocationKey] == 0:
            return data_tree

        original_time_indices = original_time_indices[Index].to_dataset()

        # Increment the new time indices to follow the original time indices
        time_indices[TimeIndex] = time_indices[TimeIndex] + original_time_indices.sizes[LocationKey]

        # Combine the new and original time indices
        combined_time_indices = xr.concat([original_time_indices, time_indices], dim=LocationKey)
        combined_time_indices = combined_time_indices.sortby(SortedTime)

        # Update the Location coordinates so they are sequential after combining the original and new time indices
        combined_time_indices[LocationKey] = np.arange(combined_time_indices.sizes[LocationKey])

        # Rewrite the last elements of the combined time indices to the data lake
        self._replace_last_elements(
            data_type=data_type,
            data_set=combined_time_indices.isel(
                {LocationKey: slice(0, original_time_indices.sizes[LocationKey])}
            ),
            group=Index,
            sub_type=sub_type
        )

        # Update the indices in the data tree we are about to add to the data lake
        data_tree[Index] = combined_time_indices.isel(
            {LocationKey: slice(original_time_indices.sizes[LocationKey], None)}
        )

        return data_tree
