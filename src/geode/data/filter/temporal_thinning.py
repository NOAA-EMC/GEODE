"""Temporal thinning filter for GEODE observation DataTrees."""

import datetime
from typing import Any

import numpy as np
import pandas as pd
import xarray as xr

from geode.data.filter.base import AndFilter
from geode.data.filter.factory import register_filter
from geode.data.keys import IsSortedFlag, LocationKey, TimeKey


def _to_nanoseconds(
    value: float | str | datetime.timedelta | np.timedelta64 | pd.Timedelta,
    units: str = "s",
) -> int:
    """Convert a duration specification into strictly positive integer nanoseconds."""
    if isinstance(value, (bool, np.bool_)):
        raise TypeError(f"Invalid time duration: {value!r}")

    if isinstance(value, (datetime.timedelta, np.timedelta64, pd.Timedelta)):
        td = pd.to_timedelta(value)
    elif isinstance(value, (int, float, np.number)):
        if not np.isfinite(float(value)):
            raise ValueError(f"Time duration must be finite, got: {value!r}")
        td = pd.to_timedelta(float(value), unit=units)
    else:
        td = pd.to_timedelta(value)

    if pd.isna(td):
        raise ValueError(f"Invalid time duration: {value!r}")

    ns = int(td.value)
    if ns <= 0:
        raise ValueError(f"Time duration must be positive, got: {value!r}")
    return ns


def _ref_to_nanoseconds(reference_time: str | pd.Timestamp | np.datetime64) -> int:
    """Convert an anchor timestamp into epoch nanoseconds."""
    if isinstance(reference_time, (bool, np.bool_, int, float, np.number)):
        raise TypeError(f"Invalid reference_time: {reference_time!r}")
    ts = pd.Timestamp(reference_time)
    if pd.isna(ts):
        raise ValueError(f"Invalid reference_time: {reference_time!r}")
    if ts.tzinfo is not None:
        ts = ts.tz_convert("UTC")
    return int(ts.value)


def _normalize_keys(keys: str | list[str] | tuple[str, ...] | None) -> list[str]:
    if keys is None:
        return []
    if isinstance(keys, str):
        return [keys]
    return list(keys)


def _int_median(values: np.ndarray) -> int:
    """Compute exact integer median without float64 precision loss."""
    sorted_vals = np.sort(values)
    n = len(sorted_vals)
    mid = n // 2
    if n % 2 == 1:
        return int(sorted_vals[mid])
    a = int(sorted_vals[mid - 1])
    b = int(sorted_vals[mid])
    return a + (b - a) // 2


def _group_positions(
    datatree: xr.DataTree,
    indices: np.ndarray,
    keys: list[str],
) -> list[np.ndarray]:
    """Return lists of positions into indices grouped by the given DataTree keys."""
    if not keys:
        return [np.arange(len(indices), dtype=np.int64)]

    cols = {k: np.asarray(datatree[k].variable.values)[indices] for k in keys}
    df = pd.DataFrame(cols)
    return [
        np.asarray(pos, dtype=np.int64)
        for pos in df.groupby(keys, sort=False, dropna=False).indices.values()
    ]


@register_filter("temporal_thinning")
class TemporalThinningFilter(AndFilter):
    """Subsamples observations along the Location dimension by time interval or spacing.

    Supports optional `group_by` (e.g., station ID) for independent per-group thinning
    and `profile_key` (e.g., sounding/record ID) to keep or drop entire vertical profiles.
    """

    def __init__(self, arg: dict[str, Any]):
        super().__init__(arg)

    def apply(self, datatree: xr.DataTree) -> xr.DataTree:
        was_sorted = bool(datatree.attrs.get(IsSortedFlag, False))
        time_key = self.arg.get("time_key", TimeKey)
        times = np.asarray(datatree[time_key].variable.values, dtype="datetime64[ns]")

        valid_mask = ~np.isnat(times)
        valid_indices = np.where(valid_mask)[0]
        if len(valid_indices) == 0:
            result = datatree.map_over_datasets(
                lambda ds: ds.isel({LocationKey: []}) if LocationKey in ds.dims else ds
            )
            result.attrs[IsSortedFlag] = was_sorted
            return result

        if self.arg.get("interval") is None and self.arg.get("min_spacing") is None:
            return datatree

        units = self.arg.get("units", "s")
        strategy = self.arg.get("strategy", "center")
        align = self.arg.get("align", "center")
        seed = self.arg.get("seed", 42)
        ref_ns = _ref_to_nanoseconds(
            self.arg.get("reference_time", "1970-01-01T00:00:00")
        )
        group_keys = _normalize_keys(self.arg.get("group_by"))
        profile_keys = _normalize_keys(self.arg.get("profile_key"))
        profile_time = self.arg.get("profile_time", "min")

        use_interval = self.arg.get("interval") is not None
        step_ns = _to_nanoseconds(
            self.arg["interval"] if use_interval else self.arg["min_spacing"],
            units=units,
        )

        selected_chunks: list[np.ndarray] = []

        if profile_keys:
            # Build group and profile membership from all Location indices so
            # selected profiles retain levels with NaT timestamps.
            all_indices = np.arange(len(times), dtype=np.int64)
            groups = _group_positions(datatree, all_indices, group_keys)

            for group_idx, pos in enumerate(groups):
                group_all_indices = all_indices[pos]
                group_seed = seed + group_idx

                profile_positions = _group_positions(
                    datatree, group_all_indices, profile_keys
                )
                rep_times_list: list[int] = []
                valid_profile_ids: list[int] = []

                for p_idx, p_pos in enumerate(profile_positions):
                    p_loc_indices = group_all_indices[p_pos]
                    p_valid_mask = valid_mask[p_loc_indices]
                    if not np.any(p_valid_mask):
                        continue
                    p_times = times[p_loc_indices[p_valid_mask]].view(np.int64)
                    if profile_time == "min":
                        rep_time = int(np.min(p_times))
                    elif profile_time == "max":
                        rep_time = int(np.max(p_times))
                    else:  # "median"
                        rep_time = _int_median(p_times)
                    rep_times_list.append(rep_time)
                    valid_profile_ids.append(p_idx)

                if not valid_profile_ids:
                    continue

                kept_profiles = self._thin_single_series(
                    sub_times_ns=np.asarray(rep_times_list, dtype=np.int64),
                    valid_indices=np.asarray(valid_profile_ids, dtype=np.int64),
                    use_interval=use_interval,
                    step_ns=step_ns,
                    ref_ns=ref_ns,
                    align=align,
                    strategy=strategy,
                    seed=group_seed,
                )
                for p_idx in kept_profiles:
                    selected_chunks.append(group_all_indices[profile_positions[p_idx]])
        else:
            sub_times_ns = times[valid_indices].view(np.int64)
            groups = _group_positions(datatree, valid_indices, group_keys)

            for group_idx, pos in enumerate(groups):
                group_valid_indices = valid_indices[pos]
                group_times_ns = sub_times_ns[pos]
                group_seed = seed + group_idx

                kept = self._thin_single_series(
                    sub_times_ns=group_times_ns,
                    valid_indices=group_valid_indices,
                    use_interval=use_interval,
                    step_ns=step_ns,
                    ref_ns=ref_ns,
                    align=align,
                    strategy=strategy,
                    seed=group_seed,
                )
                selected_chunks.append(kept)

        selected = (
            np.sort(np.concatenate(selected_chunks))
            if selected_chunks
            else np.empty(0, dtype=np.int64)
        )

        result = datatree.map_over_datasets(
            lambda ds: (
                ds.isel({LocationKey: selected}) if LocationKey in ds.dims else ds
            )
        )
        result.attrs[IsSortedFlag] = was_sorted
        return result

    @classmethod
    def _thin_single_series(
        cls,
        sub_times_ns: np.ndarray,
        valid_indices: np.ndarray,
        use_interval: bool,
        step_ns: int,
        ref_ns: int,
        align: str,
        strategy: str,
        seed: int,
    ) -> np.ndarray:
        if use_interval:
            return cls._thin_indices_interval(
                sub_times_ns=sub_times_ns,
                valid_indices=valid_indices,
                interval_ns=step_ns,
                ref_ns=ref_ns,
                align=align,
                strategy=strategy,
                seed=seed,
            )
        return cls._thin_indices_spacing(
            sub_times_ns=sub_times_ns,
            valid_indices=valid_indices,
            spacing_ns=step_ns,
            ref_ns=ref_ns,
            strategy=strategy,
            seed=seed,
        )

    @staticmethod
    def _thin_indices_interval(
        sub_times_ns: np.ndarray,
        valid_indices: np.ndarray,
        interval_ns: int,
        ref_ns: int,
        align: str,
        strategy: str,
        seed: int,
    ) -> np.ndarray:
        offset_ns = ref_ns - (interval_ns // 2) if align == "center" else ref_ns
        bin_ids = (sub_times_ns - offset_ns) // interval_ns

        if strategy == "center":
            bin_centers_ns = (
                ref_ns + bin_ids * interval_ns
                if align == "center"
                else ref_ns + bin_ids * interval_ns + (interval_ns // 2)
            )
            dist = np.abs(sub_times_ns - bin_centers_ns)
            order = np.lexsort((dist, bin_ids))
        elif strategy == "first":
            order = np.lexsort((sub_times_ns, bin_ids))
        elif strategy == "last":
            order = np.lexsort((-sub_times_ns, bin_ids))
        elif strategy == "random":
            rand_keys = np.random.default_rng(seed).random(len(bin_ids))
            order = np.lexsort((rand_keys, bin_ids))
        else:
            raise ValueError(f"Invalid temporal thinning strategy: {strategy}")

        sorted_bins = bin_ids[order]
        first_in_bin = np.r_[True, sorted_bins[1:] != sorted_bins[:-1]]
        return np.sort(valid_indices[order[first_in_bin]])

    @staticmethod
    def _thin_indices_spacing(
        sub_times_ns: np.ndarray,
        valid_indices: np.ndarray,
        spacing_ns: int,
        ref_ns: int,
        strategy: str,
        seed: int,
    ) -> np.ndarray:
        idx_tiebreaker = np.arange(len(sub_times_ns))
        selected: list[int] = []

        if strategy == "first":
            order = np.lexsort((idx_tiebreaker, sub_times_ns))
            last_accepted: int | None = None
            for idx in order:
                t = int(sub_times_ns[idx])
                if last_accepted is None or (t - last_accepted) >= spacing_ns:
                    last_accepted = t
                    selected.append(int(valid_indices[idx]))
            return np.sort(np.asarray(selected, dtype=np.int64))

        if strategy == "last":
            order = np.lexsort((idx_tiebreaker, -sub_times_ns))
            last_accepted = None
            for idx in order:
                t = int(sub_times_ns[idx])
                if last_accepted is None or (last_accepted - t) >= spacing_ns:
                    last_accepted = t
                    selected.append(int(valid_indices[idx]))
            return np.sort(np.asarray(selected, dtype=np.int64))

        if strategy == "random":
            order = np.random.default_rng(seed).permutation(len(sub_times_ns))
        elif strategy == "center":
            nearest_k = (sub_times_ns - ref_ns + (spacing_ns // 2)) // spacing_ns
            nearest_anchor = ref_ns + nearest_k * spacing_ns
            dist = np.abs(sub_times_ns - nearest_anchor)
            order = np.lexsort((sub_times_ns, dist))
        else:
            raise ValueError(f"Invalid temporal thinning strategy: {strategy}")

        # At most one accepted timestamp can fall in any bucket of width spacing_ns,
        # so only the current and immediately adjacent buckets need to be checked.
        accepted_buckets: dict[int, int] = {}
        for idx in order:
            t = int(sub_times_ns[idx])
            bucket = t // spacing_ns
            if bucket in accepted_buckets:
                continue
            prev_t = accepted_buckets.get(bucket - 1)
            if prev_t is not None and (t - prev_t) < spacing_ns:
                continue
            next_t = accepted_buckets.get(bucket + 1)
            if next_t is not None and (next_t - t) < spacing_ns:
                continue
            accepted_buckets[bucket] = t
            selected.append(int(valid_indices[idx]))

        return np.sort(np.asarray(selected, dtype=np.int64))

    @classmethod
    def _validate(cls, arg: dict[str, Any]) -> None:
        has_interval = arg.get("interval") is not None
        has_spacing = arg.get("min_spacing") is not None

        if not has_interval and not has_spacing:
            cls._validation_error(
                "Temporal thinning requires either 'interval' or 'min_spacing'."
            )
        if has_interval and has_spacing:
            cls._validation_error(
                "Specify either 'interval' or 'min_spacing', not both."
            )

        units = arg.get("units", "s")
        try:
            if has_interval:
                _to_nanoseconds(arg["interval"], units=units)
            if has_spacing:
                _to_nanoseconds(arg["min_spacing"], units=units)
            if "reference_time" in arg:
                _ref_to_nanoseconds(arg["reference_time"])
        except (TypeError, ValueError) as exc:
            cls._validation_error(str(exc))

        if "strategy" in arg and arg["strategy"] not in (
            "center",
            "first",
            "last",
            "random",
        ):
            cls._validation_error(f"Invalid strategy: {arg['strategy']}")
        if "align" in arg and arg["align"] not in ("center", "start"):
            cls._validation_error(f"Invalid align mode: {arg['align']}")
        if "profile_time" in arg and arg["profile_time"] not in (
            "min",
            "max",
            "median",
        ):
            cls._validation_error(f"Invalid profile_time: {arg['profile_time']}")
