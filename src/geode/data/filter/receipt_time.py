from typing import Any

import numpy as np
import xarray as xr

from geode.data.filter.base import AndFilter
from geode.data.filter.factory import register_filter
from geode.data.keys import LocationKey, ReceiptTimeKey

StartTimeKey = "start_time"
EndTimeKey = "end_time"


@register_filter("receipt_time")
class ReceiptTimeFilter(AndFilter):
    def __init__(self, arg: dict[str, Any]):
        super().__init__(arg)

    def apply(self, dt: xr.DataTree) -> xr.DataTree:
        # Receipt times are not guaranteed to be sorted (e.g. backfilled
        # ingests), so select with a mask over the [start, end) window.
        receipt_times = dt[ReceiptTimeKey].values
        mask = (receipt_times >= self.arg[StartTimeKey]) & (
            receipt_times < self.arg[EndTimeKey]
        )

        if np.all(mask):
            return dt

        return dt.isel({LocationKey: mask})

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
