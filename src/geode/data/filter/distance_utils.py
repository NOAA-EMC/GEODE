"""Spatial distance, clustering, and resolution validation utilities."""

import math
import numbers
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, NoReturn

import numpy as np

try:
    from scipy.spatial import cKDTree as _cKDTree
except ImportError:
    _cKDTree = None

EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True, slots=True)
class ReducedGridCells:
    cell_keys: np.ndarray
    lat_center: np.ndarray
    lon_center: np.ndarray
    norm_lons: np.ndarray


@dataclass(frozen=True, slots=True)
class ExpandedSegments:
    flat_offsets: np.ndarray
    group_ids: np.ndarray
    new_starts: np.ndarray


@dataclass(frozen=True, slots=True)
class FlatClusters:
    flat_indices: np.ndarray
    group_starts: np.ndarray


def _is_positive_finite_number(value: Any) -> bool:
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
        return False
    val = float(value)
    return math.isfinite(val) and val > 0.0


def validate_spatial_resolution(
    arg: Any,
    error_fn: Callable[[str], NoReturn],
) -> None:
    """Validate mutually exclusive, finite, strictly positive 'grid' or 'distance'."""
    if not isinstance(arg, Mapping):
        error_fn("Arguments must be a mapping.")

    has_grid = "grid" in arg
    has_distance = "distance" in arg

    if not has_grid and not has_distance:
        error_fn("Requires either 'grid' or 'distance' key.")
    if has_grid and has_distance:
        error_fn("Specify either 'grid' or 'distance', not both.")

    if has_grid:
        grid = arg["grid"]
        if isinstance(grid, (list, tuple)):
            valid_grid = len(grid) == 2 and all(
                _is_positive_finite_number(v) for v in grid
            )
        elif isinstance(grid, np.ndarray):
            valid_grid = (
                grid.ndim == 1
                and grid.shape == (2,)
                and all(_is_positive_finite_number(v) for v in grid)
            )
        else:
            valid_grid = _is_positive_finite_number(grid)

        if not valid_grid:
            error_fn(
                f"Invalid 'grid': {grid!r}. Expected a finite positive number "
                "or a 2-element sequence of finite positive numbers."
            )

    if has_distance and not _is_positive_finite_number(arg["distance"]):
        error_fn(
            f"Invalid 'distance': {arg['distance']!r}. Expected a finite positive number."
        )


def parse_grid_resolution(grid: Any) -> tuple[float, float]:
    """Normalize scalar or 2-element grid specification into ``(dlat, dlon)``."""
    if np.ndim(grid) == 0:
        dlat = dlon = float(grid)
    else:
        dlat, dlon = float(grid[0]), float(grid[1])
    return dlat, dlon


def compute_reduced_grid_cells(
    lats: np.ndarray,
    lons: np.ndarray,
    dlat: float,
    dlon: float,
) -> ReducedGridCells:
    """Compute equal-area reduced lat/lon grid cell keys and cell centers."""
    norm_lons = np.mod(lons, 360.0)
    norm_lons[norm_lons >= 360.0] = 0.0

    lat_bins = np.floor((lats + 90.0) / dlat).astype(np.int64)
    lat_center = np.clip((lat_bins + 0.5) * dlat - 90.0, -90.0, 90.0)
    n_lon = np.maximum(
        1, np.round(360.0 * np.cos(np.radians(lat_center)) / dlon)
    ).astype(np.int64)
    lon_bins = np.minimum(
        np.floor(norm_lons / 360.0 * n_lon).astype(np.int64), n_lon - 1
    )
    center_lon = (lon_bins + 0.5) * (360.0 / n_lon)

    max_lon_bins = int(np.ceil(360.0 / dlon)) + 1
    cell_keys = lat_bins * max_lon_bins + lon_bins
    return ReducedGridCells(
        cell_keys=cell_keys,
        lat_center=lat_center,
        lon_center=center_lon,
        norm_lons=norm_lons,
    )


def expand_segment_indices(
    starts: np.ndarray,
    counts: np.ndarray,
) -> ExpandedSegments:
    """Vectorized expansion of contiguous ``[start, start + count)`` ranges."""
    n_groups = len(counts)
    if n_groups == 0:
        empty = np.empty(0, dtype=np.int64)
        return ExpandedSegments(empty, empty, empty)

    total = int(counts.sum())
    group_ids = np.repeat(np.arange(n_groups, dtype=np.int64), counts)
    new_starts = np.zeros(n_groups, dtype=np.int64)
    if n_groups > 1:
        new_starts[1:] = np.cumsum(counts[:-1])

    within_offset = np.arange(total, dtype=np.int64) - new_starts[group_ids]
    flat_offsets = starts[group_ids] + within_offset
    return ExpandedSegments(flat_offsets, group_ids, new_starts)


def latlon_to_cartesian(lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    """Convert latitude/longitude in degrees to 3D unit-sphere Cartesian coordinates."""
    lat_rad = np.radians(lats)
    lon_rad = np.radians(lons)
    cos_lat = np.cos(lat_rad)
    return np.column_stack(
        (
            cos_lat * np.cos(lon_rad),
            cos_lat * np.sin(lon_rad),
            np.sin(lat_rad),
        )
    )


def _nearest_leader_ids(
    xyz: np.ndarray,
    leaders_xyz: np.ndarray,
    leader_indices: list[int],
    chord: float,
) -> np.ndarray:
    """Index of the nearest leader for every point, without SciPy.

    Gives the same assignment as a k-d tree query. Points are binned into voxels of
    width ``chord``. Every point is within ``2 * chord`` of some leader: it is within
    ``chord`` of the first point of its sub-voxel, which is a leader or within ``chord``
    of one. So its nearest leader is at most two voxels away on each axis. Searching
    the 27 voxels around a point finds every leader within ``chord``, so when the best
    of those is within ``chord`` it is the nearest. Otherwise the search widens to the
    125 voxels within two.
    """
    chord_sq = chord * chord
    coarse = np.floor(xyz / chord).astype(np.int64)
    near = tuple(
        (dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
    )
    wide = tuple(
        (dx, dy, dz)
        for dx in range(-2, 3)
        for dy in range(-2, 3)
        for dz in range(-2, 3)
    )

    # Leaders by their own voxel, and by every voxel within one of it
    own: dict[tuple[int, int, int], list[tuple[int, float, float, float]]] = {}
    nearby: dict[tuple[int, int, int], list[tuple[int, float, float, float]]] = {}
    for cid, (lx, ly, lz, vx, vy, vz) in enumerate(
        zip(
            leaders_xyz[:, 0].tolist(),
            leaders_xyz[:, 1].tolist(),
            leaders_xyz[:, 2].tolist(),
            coarse[leader_indices, 0].tolist(),
            coarse[leader_indices, 1].tolist(),
            coarse[leader_indices, 2].tolist(),
        )
    ):
        entry = (cid, lx, ly, lz)
        own.setdefault((vx, vy, vz), []).append(entry)
        for dx, dy, dz in near:
            nearby.setdefault((vx + dx, vy + dy, vz + dz), []).append(entry)

    def closest(px, py, pz, candidates, best_cid, best_d):
        for cid, lx, ly, lz in candidates:
            d = (px - lx) ** 2 + (py - ly) ** 2 + (pz - lz) ** 2
            if d < best_d:
                best_d = d
                best_cid = cid
        return best_cid, best_d

    ids = [0] * len(xyz)
    for idx, (px, py, pz, vx, vy, vz) in enumerate(
        zip(
            xyz[:, 0].tolist(),
            xyz[:, 1].tolist(),
            xyz[:, 2].tolist(),
            coarse[:, 0].tolist(),
            coarse[:, 1].tolist(),
            coarse[:, 2].tolist(),
        )
    ):
        best_cid, best_d = closest(
            px, py, pz, nearby.get((vx, vy, vz), ()), -1, math.inf
        )
        if best_d > chord_sq:
            for dx, dy, dz in wide:
                best_cid, best_d = closest(
                    px,
                    py,
                    pz,
                    own.get((vx + dx, vy + dy, vz + dz), ()),
                    best_cid,
                    best_d,
                )
        ids[idx] = best_cid
    return np.array(ids, dtype=np.int64)


def cluster_by_distance_flat(
    lats: np.ndarray,
    lons: np.ndarray,
    distance_km: float,
) -> FlatClusters:
    """Group points within ``distance_km`` using 3D Cartesian voxel leader clustering.

    Returns ``FlatClusters`` where ``flat_indices`` concatenates member indices
    for each cluster and ``group_starts`` gives the start offset of each cluster
    in ``flat_indices``.
    """
    if not math.isfinite(distance_km) or distance_km <= 0.0:
        raise ValueError(
            f"distance_km must be a finite positive number, got {distance_km!r}"
        )

    n_obs = len(lats)
    if n_obs == 0:
        empty = np.empty(0, dtype=np.int64)
        return FlatClusters(empty, empty)
    if distance_km >= np.pi * EARTH_RADIUS_KM:
        return FlatClusters(
            np.arange(n_obs, dtype=np.int64),
            np.zeros(1, dtype=np.int64),
        )

    xyz = latlon_to_cartesian(lats, lons)
    half_angle = min(float(distance_km) / (2.0 * EARTH_RADIUS_KM), np.pi / 2.0)
    chord = 2.0 * np.sin(half_angle)
    chord_sq = chord * chord

    # Sub-voxel width chord / sqrt(3) guarantees every point in a sub-voxel lies
    # within `chord` of that sub-voxel's first observation.
    sub_chord = chord / math.sqrt(3.0)
    sub_voxels = np.floor(xyz / sub_chord).astype(np.int64)
    v_min = int(sub_voxels.min())
    v_max = int(sub_voxels.max())

    if (v_min >= -(1 << 20)) and (v_max < (1 << 20)):
        bias = 1 << 20
        voxel_keys = (
            ((sub_voxels[:, 0] + bias) << 42)
            | ((sub_voxels[:, 1] + bias) << 21)
            | (sub_voxels[:, 2] + bias)
        )
        order = np.argsort(voxel_keys, kind="stable")
        sorted_keys = voxel_keys[order]
        first_in_voxel = np.r_[True, sorted_keys[1:] != sorted_keys[:-1]]
    else:
        order = np.lexsort((sub_voxels[:, 2], sub_voxels[:, 1], sub_voxels[:, 0]))
        sv = sub_voxels[order]
        first_in_voxel = np.r_[
            True,
            (sv[1:, 0] != sv[:-1, 0])
            | (sv[1:, 1] != sv[:-1, 1])
            | (sv[1:, 2] != sv[:-1, 2]),
        ]

    seed_indices = np.sort(order[first_in_voxel])
    seed_xyz = xyz[seed_indices]
    coarse_voxels = np.floor(seed_xyz / chord).astype(np.int64)

    neighbor_offsets = tuple(
        (dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
    )
    voxel_leaders: dict[tuple[int, int, int], list[tuple[float, float, float]]] = {}
    leader_indices: list[int] = []

    for s_idx, px, py, pz, vx, vy, vz in zip(
        seed_indices.tolist(),
        seed_xyz[:, 0].tolist(),
        seed_xyz[:, 1].tolist(),
        seed_xyz[:, 2].tolist(),
        coarse_voxels[:, 0].tolist(),
        coarse_voxels[:, 1].tolist(),
        coarse_voxels[:, 2].tolist(),
    ):
        candidates = voxel_leaders.get((vx, vy, vz))
        if candidates is not None:
            covered = False
            for lx, ly, lz in candidates:
                dx = px - lx
                dy = py - ly
                dz = pz - lz
                if dx * dx + dy * dy + dz * dz <= chord_sq:
                    covered = True
                    break
            if covered:
                continue

        leader_indices.append(s_idx)
        entry = (px, py, pz)
        for dx, dy, dz in neighbor_offsets:
            n_key = (vx + dx, vy + dy, vz + dz)
            bucket = voxel_leaders.get(n_key)
            if bucket is None:
                voxel_leaders[n_key] = [entry]
            else:
                bucket.append(entry)

    n_clusters = len(leader_indices)
    if n_clusters == 1:
        return FlatClusters(
            np.arange(n_obs, dtype=np.int64),
            np.zeros(1, dtype=np.int64),
        )

    leaders_xyz = xyz[leader_indices]

    if n_clusters <= 2048:
        chunk_size = max(1, 2_000_000 // n_clusters)
        cluster_ids = np.empty(n_obs, dtype=np.int64)
        leaders_T = np.ascontiguousarray(leaders_xyz.T)
        for start in range(0, n_obs, chunk_size):
            end = min(start + chunk_size, n_obs)
            dots = xyz[start:end] @ leaders_T
            cluster_ids[start:end] = np.argmax(dots, axis=1)
    elif _cKDTree is not None:
        tree = _cKDTree(leaders_xyz)
        _, cluster_ids = tree.query(xyz, k=1, workers=-1)
        cluster_ids = np.asarray(cluster_ids, dtype=np.int64)
    else:
        cluster_ids = _nearest_leader_ids(xyz, leaders_xyz, leader_indices, chord)

    flat_indices = np.argsort(cluster_ids, kind="stable").astype(np.int64, copy=False)
    sorted_ids = cluster_ids[flat_indices]
    group_starts = np.r_[0, np.where(sorted_ids[1:] != sorted_ids[:-1])[0] + 1].astype(
        np.int64, copy=False
    )
    return FlatClusters(flat_indices, group_starts)
