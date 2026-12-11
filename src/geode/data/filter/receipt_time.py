from typing import Any

import numpy as np
import xarray as xr

from geode.data.filter.base import TemporalFilter
from geode.data.filter.factory import register_filter
from geode.data.keys import LocationKey, ReceiptTimeKey

StartTimeKey = "start_time"
EndTimeKey = "end_time"


@register_filter("receipt_time")
class ReceiptTimeFilter(TemporalFilter):
    def __init__(self, arg: dict[str, Any]):
        super().__init__(arg)

    def make_mask(self, dt: xr.DataTree) -> xr.DataArray:
        # Receipt times are not guaranteed to be sorted (e.g. backfilled
        # ingests), so select with a mask over the [start, end) window.
        receipt_times = dt[ReceiptTimeKey].values
        mask = (receipt_times >= self.arg[StartTimeKey]) & (
            receipt_times < self.arg[EndTimeKey]
        )

        return mask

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
