from typing import Any

import numpy as np
import xarray as xr

from geode.data.filter.base import AndFilter
from geode.data.filter.factory import register_filter
from geode.data.keys import TimeIndexKey, SortedTimeKey, LocationKey, TimeKey

StartTimeKey = "start_time"
EndTimeKey = "end_time"


@register_filter("time_window")
class TimeWindowFilter(AndFilter):
    def __init__(self, arg: dict[str, Any]):
        super().__init__(arg)

    def apply(self, dt: xr.DataTree) -> xr.DataTree:
        start, end = self.find_bounds(
            dt[SortedTimeKey], self.arg[StartTimeKey], self.arg[EndTimeKey]
        )

        print (f"Start: {start}, End: {end}")

        # time_indices = dt[TimeIndexKey][start:end]

        if True:
            return self._slice_window(dt, SortedTimeKey)

        return self._apply_mask(dt)

    @staticmethod
    def find_bounds(
        times: xr.DataArray,
        start_time: np.datetime64,
        end_time: np.datetime64
    ) -> tuple[int, int]:
        def _find_bound(times: xr.DataArray, target: np.datetime64) -> int:
            start = 0
            end = times.sizes[LocationKey]

            while start < end:
                current_pos = (start + end) // 2
                timestamp = times.isel({LocationKey: current_pos}).values[()]

                if timestamp < target:
                    start = current_pos + 1
                else:
                    end = current_pos

            return start

        return _find_bound(times, start_time), _find_bound(times, end_time)

    def _slice_window(self, dt: xr.DataTree, sortedIdxKey: str) -> xr.DataTree:
        start, end = self.find_bounds(dt[sortedIdxKey], self.arg[StartTimeKey], self.arg[EndTimeKey])
        return dt.map_over_datasets(
            lambda ds: ds.isel({LocationKey: slice(start, end)})
        )

    def _apply_mask(self, dt: xr.DataTree) -> xr.DataTree:
        mask = (
            (dt[TimeKey] >= self.arg[StartTimeKey])
            & (dt[TimeKey] < self.arg[EndTimeKey])
        ).values

        if not np.all(mask):
            return dt.map_over_datasets(lambda ds: ds.isel({LocationKey: mask}))

        return dt

    @classmethod
    def _validate(cls, arg: dict[str, Any]) -> None:
        if StartTimeKey not in arg:
            raise ValueError(f"Missing required key: {StartTimeKey}")
        if EndTimeKey not in arg:
            raise ValueError(f"Missing required key: {EndTimeKey}")

        if not isinstance(arg[StartTimeKey], np.datetime64):
            raise TypeError(f"{StartTimeKey} must be a np.datetime64")
        if not isinstance(arg[EndTimeKey], np.datetime64):
            raise TypeError(f"{EndTimeKey} must be a np.datetime64")
