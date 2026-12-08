from datetime import datetime
from typing import Any

import numpy as np
import xarray as xr

from geode.data.manager import data_manager


def _decode_time(value: datetime | np.datetime64 | str) -> np.datetime64:
    if isinstance(value, np.datetime64):
        return value
    if isinstance(value, datetime):
        return np.datetime64(value, "us")
    if isinstance(value, str):
        return np.datetime64(datetime.fromisoformat(value), "us")
    raise ValueError(f"Invalid time format: {value}")


def get(
    data_type: str,
    start_time: datetime | np.datetime64 | str,
    end_time: datetime | np.datetime64 | str,
    filters: list[dict[str, Any]] | None = None,
) -> xr.DataTree:
    """Retrieve observations of one data type for a time window.

    Observations are returned when ``start_time <= MetaData/dateTime < end_time``.
    Times are UTC; pass naive values.

    Args:
        data_type: Name of the data type in the lake, such as ``"atms_npp"``.
            ``geode admin --list-data-types`` lists the available names.
        start_time: Start of the window, inclusive. A ``datetime``,
            ``numpy.datetime64``, or ISO 8601 string.
        end_time: End of the window, exclusive. Same forms as ``start_time``.
        filters: Optional list of single-key filter dictionaries, for example
            ``[{"region": "conus"}, {"thinning": {"grid": 1.0}}]``. See the
            Filters page of the documentation for every filter and option.

    Returns:
        The selected observations, with the stored groups (such as
        ``MetaData`` and ``ObsValue``) and a ``Location`` dimension.

    Raises:
        ValueError: If a time cannot be parsed or a filter name is unknown.
        geode.data.filter.base.ValidationError: If filter options are invalid.

    Example:
        >>> import geode
        >>> data = geode.get(
        ...     "atms_npp",
        ...     "2026-09-15T03:00:00",
        ...     "2026-09-15T09:00:00",
        ...     filters=[{"region": "conus"}],
        ... )
    """
    return data_manager.get(
        data_type,
        _decode_time(start_time),
        _decode_time(end_time),
        filters=filters,
    )
