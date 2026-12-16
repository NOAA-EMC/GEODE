import numpy as np
import pytest

from geode.data.filter import distance_utils


class _BruteForceTree:
    """Stands in for scipy's cKDTree: exact nearest neighbour by brute force."""

    def __init__(self, points):
        self.points = np.asarray(points)

    def query(self, xyz, k=1, workers=None):
        ids = np.empty(len(xyz), dtype=np.int64)
        for start in range(0, len(xyz), 1000):
            chunk = xyz[start : start + 1000]
            d = ((chunk[:, None, :] - self.points[None, :, :]) ** 2).sum(axis=2)
            ids[start : start + 1000] = d.argmin(axis=1)
        return None, ids


def _clusters(monkeypatch, tree, lats, lons, distance_km):
    monkeypatch.setattr(distance_utils, "_cKDTree", tree)
    return distance_utils.cluster_by_distance_flat(lats, lons, distance_km=distance_km)


def test_fallback_matches_tree_query(monkeypatch):
    # More than 2048 clusters, so the k-d tree (or, without SciPy, the voxel fallback)
    # assigns points to leaders. Before the fallback searched two voxels out, this case
    # raised KeyError because some points' nearest leader was two voxels away.
    rng = np.random.default_rng(2)
    lats = rng.uniform(30, 60, 30_000)
    lons = rng.uniform(-100, -70, 30_000)

    expected = _clusters(monkeypatch, _BruteForceTree, lats, lons, 10)
    actual = _clusters(monkeypatch, None, lats, lons, 10)

    assert len(expected.group_starts) > 2048
    np.testing.assert_array_equal(actual.flat_indices, expected.flat_indices)
    np.testing.assert_array_equal(actual.group_starts, expected.group_starts)


@pytest.mark.parametrize("offset", [0.3, 1.2, 1.9])
def test_nearest_leader_up_to_two_voxels_away(offset):
    chord = 1.0
    leaders = np.array([[0.5, 0.5, 0.5], [10.5, 10.5, 10.5]])
    # Each point is `offset` voxels from the first leader along x: in the same voxel,
    # the next voxel, or two voxels away
    points = np.array([[0.5 + offset, 0.5, 0.5], [10.5, 10.5, 10.5], [0.5, 0.5, 0.5]])
    xyz = np.vstack([leaders, points])

    ids = distance_utils._nearest_leader_ids(xyz, xyz[:2], [0, 1], chord)

    np.testing.assert_array_equal(ids, [0, 1, 0, 1, 0])
