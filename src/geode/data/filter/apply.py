from typing import Any

import numpy as np
import xarray as xr

from geode.data.filter.base import AndFilter, OrFilter
from geode.data.filter.factory import make_filter
from geode.data.index import update_index
from geode.data.keys import LocationKey, TimeIndexKey

_IndexGroup = TimeIndexKey.split("/")[0]


def apply(
    datatree: xr.DataTree,
    start_time: np.datetime64,
    end_time: np.datetime64,
    filters: list[dict[str, Any]] | None = None,
):
    filters = filters or []

    # Strategicaly order the filters
    ordered_filters = []
    ordered_filters.extend([f for f in filters if "variables" in f])
    ordered_filters.extend([f for f in filters if "channels" in f])
    ordered_filters.append(
        {"time_window": {"start_time": start_time, "end_time": end_time}}
    )
    ordered_filters.extend(
        [f for f in filters if "variables" not in f and "channels" not in f]
    )

    # Apply the filters to the datatree
    and_filters = []
    or_filters = []
    for filter_dict in ordered_filters:
        filter_name, kwargs = next(iter(filter_dict.items()))
        filter = make_filter(filter_name, kwargs)
        if isinstance(filter, AndFilter):
            and_filters.append(filter)
        elif isinstance(filter, OrFilter):
            or_filters.append(filter)

    # Temporal filters are ANDed. We update the datatree with each filter's mask
    # to save computation by applying each filter sequentially
    for filter in and_filters:
        if filter.uses_index:
            datatree = _ensure_index(datatree)
        datatree = filter.apply(datatree)
        if not filter.preserves_index:
            datatree = _drop_index(datatree)

    # Spatial filters are applied with an OR operation
    if or_filters:
        if any(filter.uses_index for filter in or_filters):
            datatree = _ensure_index(datatree)
        mask = np.zeros_like(datatree[LocationKey].values, dtype=bool)
        for filter in or_filters:
            mask |= filter.make_mask(datatree)
        datatree = _drop_index(datatree)
        datatree = datatree.map_over_datasets(lambda ds: ds.isel({LocationKey: mask}))

    # /Index is an internal lookup structure and is never returned to callers.
    return _drop_index(datatree)


def _ensure_index(datatree: xr.DataTree) -> xr.DataTree:
    """Rebuild /Index only if an earlier filter invalidated (dropped) it."""
    if _IndexGroup in datatree.children:
        return datatree
    return update_index(datatree)


def _drop_index(datatree: xr.DataTree) -> xr.DataTree:
    """Remove /Index so a stale index can never be read or returned."""
    return datatree.drop_nodes(_IndexGroup, errors="ignore")
