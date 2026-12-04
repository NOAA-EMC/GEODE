from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import xarray as xr

from geode.configs.geode_config import geode_config
from geode.data.filter.time_window import TimeWindowFilter
from geode.data.index import update_index
from geode.data.keys import (
    LocationKey,
    ReceiptTimeKey,
    SortedTimeKey,
    TimeIndexKey,
    TimeKey,
)


@dataclass
class _IndexUpdate:
    start: int
    dataset: xr.Dataset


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
        self._ensure_received_time(data_tree)
        data_tree, index_update = self._refresh_indices(data_type, data_tree, sub_type)
        self._put(data_type, data_tree, sub_type, index_update=index_update)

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
        index_update: _IndexUpdate | None = None,
    ) -> None:
        raise NotImplementedError("This method should be implemented by subclasses.")

    def _open_index(
        self,
        data_type: str,
        sub_type: str | None = None,
    ) -> xr.Dataset | None:
        """Lazily open the stored ``/Index`` group, or return None if no data exists."""
        raise NotImplementedError("This method should be implemented by subclasses.")

    def _ensure_received_time(
        self,
        data_tree: xr.DataTree,
    ) -> None:
        """Add MetaData/receivedDatetime (set to the current UTC time) if the ingest didn't supply one."""
        group, name = ReceiptTimeKey.rsplit("/", 1)
        if group in data_tree.children and name in data_tree[group]:
            return
        dtype = data_tree[TimeKey].dtype
        now = np.datetime64("now").astype(dtype)
        data_tree[ReceiptTimeKey] = xr.DataArray(
            np.full(data_tree.sizes[LocationKey], now, dtype=dtype),
            dims=[LocationKey],
        )

    def _refresh_indices(
        self,
        data_type: str,
        data_tree: xr.DataTree,
        sub_type: str | None = None,
    ) -> tuple[xr.DataTree, _IndexUpdate | None]:
        if data_tree.sizes[LocationKey] == 0:
            return data_tree, None

        Index, TimeIndex = TimeIndexKey.split("/")
        SortedTime = SortedTimeKey.split("/")[1]

        data_tree = update_index(data_tree)

        stored_index = self._open_index(data_type, sub_type=sub_type)
        if stored_index is None:
            return data_tree, None

        stored_size = stored_index.sizes[LocationKey]
        new_size = data_tree.sizes[LocationKey]

        # Location is stored only at the root; /Index inherits it.
        data_tree.coords[LocationKey] = np.arange(stored_size, stored_size + new_size)

        new_indices = data_tree[Index].to_dataset(inherit=False)
        new_indices[TimeIndex] = new_indices[TimeIndex] + stored_size

        new_min = new_indices[SortedTime].isel({LocationKey: 0}).values
        tail_start, _ = TimeWindowFilter.find_bounds(
            stored_index[SortedTime], new_min, new_min
        )

        # Most common path; every new time is later than all stored times.
        if tail_start == stored_size:
            data_tree[Index] = new_indices
            return data_tree, None

        stored_tail = (
            stored_index[[SortedTime, TimeIndex]]
            .isel({LocationKey: slice(tail_start, None)})
            .drop_vars(LocationKey, errors="ignore")
            .load()
        )

        # sortby is stable, so tied stored entries stay ahead of new entries.
        merged = xr.concat([stored_tail, new_indices], dim=LocationKey).sortby(
            SortedTime
        )

        tail_size = stored_size - tail_start
        index_update = _IndexUpdate(
            start=tail_start,
            dataset=merged.isel({LocationKey: slice(0, tail_size)}),
        )
        data_tree[Index] = merged.isel({LocationKey: slice(tail_size, None)})

        return data_tree, index_update
