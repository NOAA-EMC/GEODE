"""Variable value and bounds filter for GEODE observation DataTrees."""

import datetime
import operator
from typing import Any

import numpy as np
import pandas as pd
import xarray as xr

from geode.data.filter.base import AndFilter
from geode.data.filter.factory import register_filter
from geode.data.keys import LocationKey

# Replace with `from geode.data.keys import ChannelKey, LocationKey` if exported there
_CHANNEL_DIM = "Channel"
_BYTES_ENCODING = "utf-8"
_BYTES_ERRORS = "surrogateescape"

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


def _is_scalar(value: Any) -> bool:
    """Return True for NumPy scalars plus Python/pandas datetime and timedelta types."""
    return bool(
        np.isscalar(value)
        or isinstance(
            value,
            (datetime.date, datetime.timedelta, pd.Timestamp, pd.Timedelta),
        )
    )


def _is_missing_scalar(value: Any) -> bool:
    """Return True if a scalar value is NaN or NaT."""
    if value is pd.NaT:
        return True
    if isinstance(value, (float, complex, np.floating, np.complexfloating)):
        return bool(np.isnan(value))
    if isinstance(value, (np.datetime64, np.timedelta64)):
        return bool(np.isnat(value))
    return False


def _decode_bytes(value: bytes | np.bytes_) -> str:
    """Decode a bytes scalar using the shared encoding and error policy."""
    return value.rstrip(b"\x00").decode(_BYTES_ENCODING, errors=_BYTES_ERRORS)


def _decode_bytes_array(arr: np.ndarray) -> np.ndarray:
    """Decode fixed-width bytes (S) or object arrays with bytes using one policy."""
    if arr.dtype.kind == "S":
        return np.char.decode(arr, _BYTES_ENCODING, errors=_BYTES_ERRORS)
    out = np.empty(arr.size, dtype=object)
    out[:] = [
        _decode_bytes(v) if isinstance(v, (bytes, np.bytes_)) else v
        for v in arr.ravel()
    ]
    return out.reshape(arr.shape)


def _decode_operand(value: Any) -> Any:
    """Decode bytes/np.bytes_ operands to str using the shared policy."""
    if isinstance(value, (bytes, np.bytes_)):
        return _decode_bytes(value)
    return value


def _coerce_temporal_range(
    value: np.datetime64 | np.timedelta64,
    target_dtype: np.dtype,
    var_key: str,
) -> np.datetime64 | np.timedelta64:
    """Reject coarser temporal operands that overflow target_dtype."""
    if value.dtype == target_dtype or np.isnat(value):
        return value
    try:
        common = np.promote_types(value.dtype, target_dtype)
    except TypeError as exc:
        raise ValueError(
            f"VariableBoundsFilter: temporal operand {value!r} "
            f"(dtype {value.dtype}) is incompatible with variable {var_key!r} "
            f"(dtype {target_dtype}): {exc}"
        ) from exc
    if common == target_dtype:
        try:
            converted = value.astype(target_dtype)
        except OverflowError as exc:
            raise ValueError(
                f"VariableBoundsFilter: temporal operand {value!r} is out of "
                f"range for variable {var_key!r} with dtype {target_dtype}."
            ) from exc
        if np.isnat(converted) or converted.astype(value.dtype) != value:
            raise ValueError(
                f"VariableBoundsFilter: temporal operand {value!r} is out of "
                f"range for variable {var_key!r} with dtype {target_dtype}."
            )
        return converted
    return value


def _normalize_temporal_operand(
    value: Any,
    target_dtype: np.dtype,
    var_key: str,
) -> Any:
    """Convert string/Python/pandas temporal scalars to np.datetime64 / np.timedelta64."""
    if target_dtype.kind == "M":
        if isinstance(value, str):
            try:
                parsed = pd.Timestamp(value)
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    f"VariableBoundsFilter: invalid datetime operand {value!r} for "
                    f"variable {var_key!r} (dtype {target_dtype}): {exc}"
                ) from exc
            if parsed is pd.NaT:
                raise ValueError(
                    f"VariableBoundsFilter: datetime operand {value!r} must not be "
                    f"NaT for variable {var_key!r}."
                )
            value = parsed
        if isinstance(value, pd.Timestamp):
            if value.tzinfo is not None:
                value = value.tz_convert("UTC").tz_localize(None)
            value = value.to_datetime64()
        elif isinstance(value, datetime.datetime):
            if value.tzinfo is not None:
                value = value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
            value = np.datetime64(value)
        elif isinstance(value, datetime.date):
            value = np.datetime64(value)
        if isinstance(value, np.datetime64):
            return _coerce_temporal_range(value, target_dtype, var_key)
    elif target_dtype.kind == "m":
        if isinstance(value, str):
            try:
                parsed = pd.Timedelta(value)
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    f"VariableBoundsFilter: invalid timedelta operand {value!r} for "
                    f"variable {var_key!r} (dtype {target_dtype}): {exc}"
                ) from exc
            if parsed is pd.NaT:
                raise ValueError(
                    f"VariableBoundsFilter: timedelta operand {value!r} must not be "
                    f"NaT for variable {var_key!r}."
                )
            value = parsed
        if isinstance(value, pd.Timedelta):
            value = value.to_timedelta64()
        elif isinstance(value, datetime.timedelta):
            value = np.timedelta64(value)
        if isinstance(value, np.timedelta64):
            return _coerce_temporal_range(value, target_dtype, var_key)
    return value


def _evaluate_condition(
    datatree: xr.DataTree,
    cond: dict[str, Any],
) -> xr.DataArray:
    """Evaluate a single variable condition and return a lazy 1D boolean mask over Location."""
    var_key = cond["variable"]
    try:
        da = datatree[var_key]
    except KeyError as exc:
        raise LookupError(
            f"VariableBoundsFilter: variable {var_key!r} not found in DataTree. "
            f"If a 'variables' filter is also present, ensure {var_key!r} is included in it."
        ) from exc

    if not isinstance(da, xr.DataArray):
        raise ValueError(
            f"VariableBoundsFilter: {var_key!r} must refer to a DataArray, "
            f"got {type(da).__name__}."
        )

    if "channel" in cond:
        if _CHANNEL_DIM not in da.dims:
            raise ValueError(
                f"Variable {var_key!r} has no {_CHANNEL_DIM!r} dimension "
                f"(dims: {da.dims})."
            )
        ch = int(cond["channel"])
        n_channels = da.sizes[_CHANNEL_DIM]
        if not (-n_channels <= ch < n_channels):
            raise IndexError(
                f"VariableBoundsFilter: channel index {ch} is out of range for "
                f"variable {var_key!r} with {_CHANNEL_DIM!r} size {n_channels}."
            )
        da = da.isel({_CHANNEL_DIM: ch}, drop=True)

    if LocationKey not in da.dims or da.ndim != 1:
        hint = (
            f" Specify 'channel' to select along {_CHANNEL_DIM!r}."
            if LocationKey in da.dims
            and _CHANNEL_DIM in da.dims
            and "channel" not in cond
            else ""
        )
        raise ValueError(
            f"Variable {var_key!r} must be 1D along {LocationKey!r}, "
            f"got dims {da.dims}.{hint}"
        )

    is_string_or_obj = da.dtype.kind in ("S", "U", "O")
    is_temporal = da.dtype.kind in ("M", "m")
    if da.dtype.kind in ("S", "O"):
        out_dtype = (
            np.dtype(f"U{max(1, da.dtype.itemsize)}")
            if da.dtype.kind == "S"
            else object
        )
        da = xr.apply_ufunc(
            _decode_bytes_array,
            da,
            dask="parallelized",
            output_dtypes=[out_dtype],
        )

    def _op_val(value: Any) -> Any:
        if is_string_or_obj:
            return _decode_operand(value)
        if is_temporal:
            return _normalize_temporal_operand(value, da.dtype, var_key)
        return value

    inclusive = cond.get("inclusive", "both")
    valid = da.notnull() if da.dtype.kind == "O" else None
    mask: xr.DataArray | None = None

    def _and(expr: xr.DataArray) -> None:
        nonlocal mask
        mask = expr if mask is None else (mask & expr)

    def _cmp(fn: Any, value: Any) -> xr.DataArray:
        if valid is not None:
            return fn(da.where(valid, value), value) & valid
        return fn(da, value)

    def _notnull() -> xr.DataArray:
        return valid if valid is not None else da.notnull()

    try:
        if "min" in cond:
            op = operator.ge if inclusive in ("both", "left") else operator.gt
            _and(_cmp(op, _op_val(cond["min"])))
        if "max" in cond:
            op = operator.le if inclusive in ("both", "right") else operator.lt
            _and(_cmp(op, _op_val(cond["max"])))
        if "eq" in cond:
            _and(da == _op_val(cond["eq"]))
        if "ne" in cond:
            _and((da != _op_val(cond["ne"])) & _notnull())
        if "gt" in cond:
            _and(_cmp(operator.gt, _op_val(cond["gt"])))
        if "ge" in cond:
            _and(_cmp(operator.ge, _op_val(cond["ge"])))
        if "lt" in cond:
            _and(_cmp(operator.lt, _op_val(cond["lt"])))
        if "le" in cond:
            _and(_cmp(operator.le, _op_val(cond["le"])))
        if "between" in cond:
            low, high = (_op_val(v) for v in cond["between"])
            left_op = operator.ge if inclusive in ("both", "left") else operator.gt
            right_op = operator.le if inclusive in ("both", "right") else operator.lt
            _and(_cmp(left_op, low) & _cmp(right_op, high))
        if "is_in" in cond:
            _and(da.isin([_op_val(v) for v in cond["is_in"]]))
        if "not_in" in cond:
            _and(~da.isin([_op_val(v) for v in cond["not_in"]]) & _notnull())
    except TypeError as exc:
        raise ValueError(
            f"VariableBoundsFilter: operand type is incompatible with variable "
            f"{var_key!r} (dtype {da.dtype}): {exc}"
        ) from exc

    if mask is None:
        raise ValueError(
            f"VariableBoundsFilter: condition for {var_key!r} must specify at least "
            f"one operator from {sorted(_VALID_OPERATORS)}."
        )
    return mask


@register_filter("variable_bounds")
class VariableBoundsFilter(AndFilter):
    """Filters observations along the Location dimension by variable values or bounds.

    Supports single-condition dicts or a ``conditions`` list (combined with logical AND),
    and can be chained across multiple filters in a GEODE request. Returns ``dt``
    unchanged when every observation passes.

    ``inclusive`` applies to ``min`` (left bound), ``max`` (right bound), and ``between``.
    Single-sided ``min``/``max`` conditions accept only ``"both"`` or ``"neither"``;
    ``"left"`` and ``"right"`` require ``between`` or both ``min`` and ``max``.

    For ``datetime64`` variables, naive ``datetime.datetime``, ``pd.Timestamp``,
    and ISO-8601 string operands are treated as UTC; timezone-aware values are
    converted to UTC before comparison. Operands outside the variable's dtype
    range (for example ``datetime.date(9999, 12, 31)`` against ``datetime64[ns]``)
    raise ``ValueError``.

    Bytes arrays (``S`` and ``object`` containing ``bytes``) and ``bytes`` operands
    are decoded as UTF-8 with ``errors="surrogateescape"`` so invalid byte sequences
    stay distinct and round-trip losslessly without raising ``UnicodeDecodeError``
    (filtering preserves the original stored bytes in the returned ``DataTree``).
    """

    def apply(self, dt: xr.DataTree) -> xr.DataTree:
        conditions = _extract_conditions(self.arg)

        combined_mask = _evaluate_condition(dt, conditions[0])
        for cond in conditions[1:]:
            cond_mask = _evaluate_condition(dt, cond)
            combined_mask, cond_mask = xr.align(
                combined_mask, cond_mask, join="exact"
            )
            combined_mask = combined_mask & cond_mask

        try:
            mask_values = np.asarray(combined_mask.compute())
        except TypeError:
            for cond in conditions:
                try:
                    _evaluate_condition(dt, cond).compute()
                except TypeError as inner:
                    ch_info = (
                        f" (channel {cond['channel']})" if "channel" in cond else ""
                    )
                    raise ValueError(
                        f"VariableBoundsFilter: TypeError while evaluating condition "
                        f"for variable {cond['variable']!r}{ch_info} (check operand "
                        f"type compatibility): {inner}"
                    ) from inner
            raise

        if mask_values.all():
            return dt

        selected = np.flatnonzero(mask_values)
        return dt.map_over_datasets(
            lambda ds: (
                ds.isel({LocationKey: selected}) if LocationKey in ds.dims else ds
            )
        )

    @classmethod
    def _validate(cls, arg: Any) -> None:
        if not isinstance(arg, dict):
            cls._validation_error(
                f"Filter argument must be a dict, got {type(arg).__name__}."
            )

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

            for op in sorted(ops - {"between", "is_in", "not_in"}):
                val = cond[op]
                if _is_missing_scalar(val):
                    cls._validation_error(
                        f"Condition {idx}: '{op}' must not be NaN or NaT."
                    )
                if not _is_scalar(val):
                    cls._validation_error(
                        f"Condition {idx}: '{op}' requires a scalar value."
                    )

            if "channel" in cond:
                ch = cond["channel"]
                if isinstance(ch, (bool, np.bool_)) or not isinstance(
                    ch, (int, np.integer)
                ):
                    cls._validation_error(
                        f"Condition {idx}: 'channel' must be an integer index, got {ch!r}."
                    )

            if "min" in cond and "max" in cond:
                low_cmp = _decode_operand(cond["min"])
                high_cmp = _decode_operand(cond["max"])
                try:
                    bounds_reversed = low_cmp > high_cmp
                except TypeError:
                    cls._validation_error(
                        f"Condition {idx}: 'min' and 'max' must be comparable."
                    )
                else:
                    if bounds_reversed:
                        cls._validation_error(
                            f"Condition {idx}: 'min' ({cond['min']!r}) exceeds "
                            f"'max' ({cond['max']!r})."
                        )

            if "between" in cond:
                bounds = cond["between"]
                if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
                    cls._validation_error(
                        f"Condition {idx}: 'between' must be a 2-element [low, high] sequence."
                    )
                else:
                    low, high = bounds
                    if _is_missing_scalar(low) or _is_missing_scalar(high):
                        cls._validation_error(
                            f"Condition {idx}: 'between' bounds must not be NaN or NaT."
                        )
                    if not _is_scalar(low) or not _is_scalar(high):
                        cls._validation_error(
                            f"Condition {idx}: 'between' requires scalar values."
                        )
                    low_cmp = _decode_operand(low)
                    high_cmp = _decode_operand(high)
                    try:
                        bounds_reversed = low_cmp > high_cmp
                    except TypeError:
                        cls._validation_error(
                            f"Condition {idx}: 'between' bounds must be comparable."
                        )
                    else:
                        if bounds_reversed:
                            cls._validation_error(
                                f"Condition {idx}: 'between' lower bound ({low!r}) "
                                f"exceeds upper bound ({high!r})."
                            )

            if "inclusive" in cond:
                inc = cond["inclusive"]
                if not isinstance(inc, str) or inc not in _VALID_INCLUSIVE:
                    cls._validation_error(
                        f"Condition {idx}: invalid 'inclusive' value {inc!r}."
                    )
                elif not (ops & {"min", "max", "between"}):
                    cls._validation_error(
                        f"Condition {idx}: 'inclusive' is only valid with "
                        "'min', 'max', or 'between'."
                    )
                elif inc in ("left", "right") and not (
                    "between" in ops or {"min", "max"}.issubset(ops)
                ):
                    cls._validation_error(
                        f"Condition {idx}: 'inclusive' value {inc!r} is only valid "
                        "with 'between' or both 'min' and 'max'."
                    )

            for set_op in ("is_in", "not_in"):
                if set_op in cond:
                    vals = cond[set_op]
                    if not isinstance(vals, (list, tuple, set)) or len(vals) == 0:
                        cls._validation_error(
                            f"Condition {idx}: {set_op!r} must be a non-empty "
                            "list, tuple, or set."
                        )
                    else:
                        for val in vals:
                            if _is_missing_scalar(val):
                                cls._validation_error(
                                    f"Condition {idx}: {set_op!r} must not contain "
                                    "NaN or NaT."
                                )
                            if not _is_scalar(val):
                                cls._validation_error(
                                    f"Condition {idx}: {set_op!r} elements must be "
                                    "scalar values."
                                )
