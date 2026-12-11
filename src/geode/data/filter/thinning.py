"""Spatial thinning filter for GEODE observation DataTrees."""

from typing import Any

import numpy as np
import xarray as xr

from geode.data.filter.base import TransformFilter
from geode.data.filter.distance_utils import (
    cluster_by_distance_flat,
    compute_reduced_grid_cells,
    latlon_to_cartesian,
    parse_grid_resolution,
    validate_spatial_resolution,
)
from geode.data.filter.factory import register_filter
from geode.data.keys import LatitudeKey, LocationKey, LongitudeKey


@register_filter("thinning")
class ThinningFilter(TransformFilter):
    """Subsamples observations along the Location dimension using grid or distance."""

    def __init__(self, arg: dict[str, Any]):
        super().__init__(arg)

    def apply(self, datatree: xr.DataTree) -> xr.DataTree:
        lats = np.asarray(datatree[LatitudeKey].variable.values, dtype=np.float64)
        lons = np.asarray(datatree[LongitudeKey].variable.values, dtype=np.float64)

        valid_mask = np.isfinite(lats) & np.isfinite(lons)
        valid_indices = np.where(valid_mask)[0]
        if len(valid_indices) == 0:
            return datatree.map_over_datasets(
                lambda ds: ds.isel({LocationKey: []}) if LocationKey in ds.dims else ds
            )

        grid = self.arg.get("grid")
        distance = self.arg.get("distance")
        strategy = self.arg.get("strategy", "center")
        seed = self.arg.get("seed", 42)

        # 1. Grid-based thinning (dlat, dlon with cos(lat) longitude scaling)
        if grid is not None:
            dlat, dlon = parse_grid_resolution(grid)
            selected = self._thin_indices_grid(
                lats,
                lons,
                valid_indices,
                dlat=dlat,
                dlon=dlon,
                strategy=strategy,
                seed=seed,
            )
        # 2. Distance-based thinning (km or deg)
        elif distance is not None:
            units = self.arg.get("units", "km")
            distance_km = (
                float(distance) * 111.195 if units == "deg" else float(distance)
            )
            selected = self._thin_indices_distance(
                lats,
                lons,
                valid_indices,
                distance_km=distance_km,
                strategy=strategy,
                seed=seed,
            )
        else:
            return datatree

        return datatree.map_over_datasets(
            lambda ds: (
                ds.isel({LocationKey: selected}) if LocationKey in ds.dims else ds
            )
        )

    @staticmethod
    def _thin_indices_grid(
        lats: np.ndarray,
        lons: np.ndarray,
        valid_indices: np.ndarray,
        dlat: float,
        dlon: float,
        strategy: str,
        seed: int,
    ) -> np.ndarray:
        sub_lats = lats[valid_indices]
        sub_lons = lons[valid_indices]
        grid_cells = compute_reduced_grid_cells(
            sub_lats, sub_lons, dlat=dlat, dlon=dlon
        )

        # Single O(N log N) sort with secondary tie-breaker key per strategy
        if strategy == "first":
            order = np.argsort(grid_cells.cell_keys, kind="stable")
        elif strategy == "random":
            rand_keys = np.random.default_rng(seed).random(len(grid_cells.cell_keys))
            order = np.lexsort((rand_keys, grid_cells.cell_keys))
        elif strategy == "center":
            dist_sq = (sub_lats - grid_cells.lat_center) ** 2 + (
                grid_cells.norm_lons - grid_cells.lon_center
            ) ** 2
            order = np.lexsort((dist_sq, grid_cells.cell_keys))
        else:
            raise ValueError(f"Invalid thinning strategy: {strategy}")

        sorted_cells = grid_cells.cell_keys[order]
        first_in_cell = np.r_[True, sorted_cells[1:] != sorted_cells[:-1]]
        return np.sort(valid_indices[order[first_in_cell]])

    @staticmethod
    def _thin_indices_distance(
        lats: np.ndarray,
        lons: np.ndarray,
        valid_indices: np.ndarray,
        distance_km: float,
        strategy: str,
        seed: int,
    ) -> np.ndarray:
        sub_lats = lats[valid_indices]
        sub_lons = lons[valid_indices]
        clusters = cluster_by_distance_flat(sub_lats, sub_lons, distance_km=distance_km)
        if len(clusters.group_starts) == 0:
            return np.empty(0, dtype=np.int64)

        orig = valid_indices[clusters.flat_indices]
        counts = np.diff(np.append(clusters.group_starts, len(orig)))

        if strategy == "first":
            selected = orig[clusters.group_starts]
        elif strategy == "random":
            rng = np.random.default_rng(seed)
            offsets = rng.integers(0, counts)
            selected = orig[clusters.group_starts + offsets]
        elif strategy == "center":
            # 3D Cartesian centroid avoids antimeridian (+/-180 deg) midpoint discontinuity
            xyz = latlon_to_cartesian(
                sub_lats[clusters.flat_indices], sub_lons[clusters.flat_indices]
            )
            mean_xyz = (
                np.add.reduceat(xyz, clusters.group_starts, axis=0) / counts[:, None]
            )
            group_ids = np.repeat(np.arange(len(counts)), counts)
            dist_sq = np.sum((xyz - mean_xyz[group_ids]) ** 2, axis=1)
            order = np.lexsort((dist_sq, group_ids))
            selected = orig[order[clusters.group_starts]]
        else:
            raise ValueError(f"Invalid thinning strategy: {strategy}")

        return np.sort(selected)

    @classmethod
    def _validate(cls, arg: dict[str, Any]) -> None:
        validate_spatial_resolution(arg, cls._validation_error)
        if "units" in arg and arg["units"] not in ("km", "deg"):
            cls._validation_error(f"Invalid units: {arg['units']!r}")
        if "strategy" in arg and arg["strategy"] not in ("center", "first", "random"):
            cls._validation_error(f"Invalid strategy: {arg['strategy']}")
