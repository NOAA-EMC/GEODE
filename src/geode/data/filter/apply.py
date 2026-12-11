from typing import Any

import numpy as np
import xarray as xr

from geode.data.filter.base import (
    MetaDataFilter,
    IndexFilter,
    TemporalFilter,
    GeographicFilter,
    TransformFilter,
    )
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

    filters.append(
        {"time_window": {"start_time": start_time, "end_time": end_time}}
    )

    metadata_filters = []
    index_filters = []
    temporal_filters = []
    geographic_filters = []
    transform_filters = []

    for filter_dict in filters:
        filter_name, kwargs = next(iter(filter_dict.items()))
        filter = make_filter(filter_name, kwargs)
        if isinstance(filter, MetaDataFilter):
            metadata_filters.append(filter)
        elif isinstance(filter, IndexFilter):
            index_filters.append(filter)
        elif isinstance(filter, TemporalFilter):
            temporal_filters.append(filter)
        elif isinstance(filter, GeographicFilter):
            geographic_filters.append(filter)
        elif isinstance(filter, TransformFilter):
            transform_filters.append(filter)

    for f in metadata_filters:
        datatree = f.apply(datatree)
    
    for f in index_filters:
        datatree = _ensure_index(datatree)
        datatree = f.apply(datatree)
        datatree = _drop_index(datatree)

    if temporal_filters:
        mask = np.ones(datatree[LocationKey].shape, dtype=bool)
        for f in temporal_filters:
            mask &= f.make_mask(datatree)
        datatree = datatree.isel({LocationKey: mask})

    if geographic_filters:
        mask = np.zeros(datatree[LocationKey].shape, dtype=bool)
        for f in geographic_filters:
            mask |= f.make_mask(datatree)
        datatree = datatree.isel({LocationKey: mask})
    
    for f in transform_filters:
        datatree = f.apply(datatree)

    return _drop_index(datatree)


def _ensure_index(datatree: xr.DataTree) -> xr.DataTree:
    """Rebuild /Index only if an earlier filter invalidated (dropped) it."""
    if _IndexGroup in datatree.children:
        return datatree
    return update_index(datatree)


def _drop_index(datatree: xr.DataTree) -> xr.DataTree:
    """Remove /Index so a stale index can never be read or returned."""
    return datatree.drop_nodes(_IndexGroup, errors="ignore")
