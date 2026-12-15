"""Variable value and bounds filter for GEODE observation DataTrees."""

from typing import Any

import numpy as np
import xarray as xr

from geode.data.filter.base import AndFilter
from geode.data.filter.factory import register_filter
from geode.data.keys import LocationKey

_VALID_OPERATORS = frozenset(
    {"min", "max", "eq", "ne", "gt", "ge", "lt", "le", "between", "is_in", "not_in"}
)
_VALID_INCLUSIVE = frozenset({"both", "left", "right", "neither"})
_VALID_CONDITION_KEYS = _VALID_OPERATORS | {"variable", "inclusive", "channel"}


def _extract_conditions(arg: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize either a single condition dict or a {'conditions': [...]} dict."""
    if "conditions" in arg:
        return list(arg["conditions"])
    return [arg]


def _evaluate_condition(
    datatree: xr.DataTree,
    cond: dict[str, Any],
) -> np.ndarray:
    """Evaluate a single variable condition and return a 1D boolean mask over Location."""
    var_key = cond["variable"]
    da = datatree[var_key]
    if "channel" in cond:
        if "Channel" not in da.dims:
            raise ValueError(
                f"Variable {var_key!r} has no 'Channel' dimension (dims: {da.dims})."
            )
        da = da.isel(Channel=cond["channel"])

    if LocationKey not in da.dims or da.ndim != 1:
        raise ValueError(
            f"Variable {var_key!r} must be 1D along {LocationKey!r}, "
            f"got dims {da.dims}."
        )

    values = np.asarray(da.variable.values)
    if values.dtype.kind == "S":
        values = values.astype("U")
    mask = np.ones(len(values), dtype=bool)
    inclusive = cond.get("inclusive", "both")

    if "min" in cond:
        mask &= (
            values >= cond["min"]
            if inclusive in ("both", "left")
            else values > cond["min"]
        )
    if "max" in cond:
        mask &= (
            values <= cond["max"]
            if inclusive in ("both", "right")
            else values < cond["max"]
        )
    if "eq" in cond:
        mask &= values == cond["eq"]
    if "ne" in cond:
        ne_mask = values != cond["ne"]
        if np.issubdtype(values.dtype, np.floating):
            ne_mask &= ~np.isnan(values)
        mask &= ne_mask
    if "gt" in cond:
        mask &= values > cond["gt"]
    if "ge" in cond:
        mask &= values >= cond["ge"]
    if "lt" in cond:
        mask &= values < cond["lt"]
    if "le" in cond:
        mask &= values <= cond["le"]
    if "between" in cond:
        low, high = cond["between"]
        left_ok = values >= low if inclusive in ("both", "left") else values > low
        right_ok = values <= high if inclusive in ("both", "right") else values < high
        mask &= left_ok & right_ok
    if "is_in" in cond:
        mask &= np.isin(values, list(cond["is_in"]))
    if "not_in" in cond:
        notin_mask = ~np.isin(values, list(cond["not_in"]))
        if np.issubdtype(values.dtype, np.floating):
            notin_mask &= ~np.isnan(values)
        mask &= notin_mask

    return mask


@register_filter("variable_bounds")
class VariableBoundsFilter(AndFilter):
    """Filters observations along the Location dimension by variable values or bounds.

    Supports single-condition dicts or a ``conditions`` list (combined with logical AND),
    and can be chained across multiple filters in a GEODE request.
    """

    def __init__(self, arg: dict[str, Any]):
        super().__init__(arg)

    def apply(self, datatree: xr.DataTree) -> xr.DataTree:
        conditions = _extract_conditions(self.arg)

        combined_mask: np.ndarray | None = None
        for cond in conditions:
            cond_mask = _evaluate_condition(datatree, cond)
            if combined_mask is None:
                combined_mask = cond_mask
            else:
                combined_mask &= cond_mask

        if combined_mask is None:
            return datatree

        selected = np.where(combined_mask)[0]
        return datatree.map_over_datasets(
            lambda ds: (
                ds.isel({LocationKey: selected}) if LocationKey in ds.dims else ds
            )
        )

    @classmethod
    def _validate(cls, arg: dict[str, Any]) -> None:
        if "conditions" in arg:
            if len(arg) > 1:
                cls._validation_error(
                    "Do not mix 'conditions' with top-level condition keys."
                )
            raw = arg["conditions"]
            if not isinstance(raw, (list, tuple)) or len(raw) == 0:
                cls._validation_error("'conditions' must be a non-empty list of dicts.")
            conditions = raw
        else:
            conditions = [arg]

        for idx, cond in enumerate(conditions):
            if not isinstance(cond, dict):
                cls._validation_error(f"Condition {idx} must be a dict.")

            unknown = set(cond.keys()) - _VALID_CONDITION_KEYS
            if unknown:
                cls._validation_error(
                    f"Unknown keys in condition {idx}: {sorted(unknown)}"
                )

            var = cond.get("variable")
            if not isinstance(var, str) or not var.strip():
                cls._validation_error(
                    f"Condition {idx} requires a non-empty string 'variable'."
                )

            ops = set(cond.keys()) & _VALID_OPERATORS
            if not ops:
                cls._validation_error(
                    f"Condition {idx} requires at least one operator from "
                    f"{sorted(_VALID_OPERATORS)}."
                )

            if "channel" in cond:
                ch = cond["channel"]
                if isinstance(ch, bool) or not isinstance(ch, int):
                    cls._validation_error(
                        f"Condition {idx}: 'channel' must be an integer index, got {ch!r}."
                    )

            if "min" in cond and "max" in cond:
                try:
                    bounds_reversed = cond["min"] > cond["max"]
                except TypeError:
                    cls._validation_error(
                        f"Condition {idx}: 'min' and 'max' must be comparable."
                    )
                if bounds_reversed:
                    cls._validation_error(
                        f"Condition {idx}: 'min' ({cond['min']}) exceeds 'max' ({cond['max']})."
                    )

            if "between" in cond:
                bounds = cond["between"]
                if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
                    cls._validation_error(
                        f"Condition {idx}: 'between' must be a 2-element [low, high] sequence."
                    )
                low, high = bounds
                try:
                    bounds_reversed = low > high
                except TypeError:
                    cls._validation_error(
                        f"Condition {idx}: 'between' bounds must be comparable."
                    )
                if bounds_reversed:
                    cls._validation_error(
                        f"Condition {idx}: 'between' lower bound ({low}) "
                        f"exceeds upper bound ({high})."
                    )

            if "inclusive" in cond and cond["inclusive"] not in _VALID_INCLUSIVE:
                cls._validation_error(
                    f"Condition {idx}: invalid 'inclusive' value {cond['inclusive']!r}."
                )

            for set_op in ("is_in", "not_in"):
                if set_op in cond:
                    vals = cond[set_op]
                    if not isinstance(vals, (list, tuple, set)) or len(vals) == 0:
                        cls._validation_error(
                            f"Condition {idx}: {set_op!r} must be a non-empty sequence."
                        )
