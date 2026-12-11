import os
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import icechunk as ic
import numpy as np
import xarray as xr
import zarr

from geode.configs.geode_config import geode_config
from geode.data.filter.apply import apply
from geode.data.keys import LocationKey, TimeIndexKey
from geode.data.manager.manager_base import DataManager, _IndexUpdate

# Millisecond resolution preserves sub-second timing (e.g. NEXRAD radials,
# satellite scan lines) while keeping int64 range well beyond any need.
DATETIME_UNITS = "milliseconds since 1970-01-01"
DATETIME_ENCODING = {"units": DATETIME_UNITS, "dtype": "int64"}
_COARSER_THAN_MS = {"Y", "M", "W", "D", "h", "m", "s"}


def _cast_times_to_ms(dataset: xr.Dataset) -> xr.Dataset:
    """Losslessly upcast datetime variables coarser than milliseconds.

    xarray refuses to encode data with units finer than its resolution, so
    e.g. ``datetime64[s]`` data can't be written as ``milliseconds since``.
    """
    coarse = {
        name: var.astype("datetime64[ms]")
        for name, var in dataset.variables.items()
        if np.issubdtype(var.dtype, np.datetime64)
        and np.datetime_data(var.dtype)[0] in _COARSER_THAN_MS
    }
    return dataset.assign(coarse) if coarse else dataset


def _datetime_encoding(data_tree: xr.DataTree) -> dict[str, dict[str, dict]]:
    """Build a fixed encoding for every datetime64 variable in the tree.

    Without this, xarray infers units from the first batch written (for
    example ``days since <first value>``), and later appends that need finer
    resolution can't be represented in those stored units.
    """
    encoding = {}
    for node in data_tree.subtree:
        node_encoding = {
            name: dict(DATETIME_ENCODING)
            for name, var in node.to_dataset(inherit=False).variables.items()
            if np.issubdtype(var.dtype, np.datetime64)
        }
        if node_encoding:
            encoding[node.path] = node_encoding
    return encoding


@contextmanager
def _fail_on_unfaithful_times() -> Iterator[None]:
    """Escalate xarray's lossy time serialization warning to an error.

    On append, xarray may encode times with different units than those stored
    in the array attributes, which silently corrupts the values on read.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "error",
            message="Times can't be serialized faithfully",
            category=UserWarning,
        )
        yield


class AppendSchemaError(ValueError):
    """Raised when data to append does not have the variables already stored."""


class DimensionSizeError(AppendSchemaError):
    """Raised when data to append has a dimension other than Location of another size."""


def _check_append_schema(store: Any, data_tree: xr.DataTree, data_type: str) -> None:
    """Reject an append whose variables differ from what is stored.

    Appending along Location only extends the variables being written, so a variable
    missing from the new data stops growing and rows no longer line up. Every other
    dimension must keep its size. Check every group before writing any of them.
    """
    root = zarr.open_group(store, mode="r")
    for node in data_tree.subtree:
        dataset = node.to_dataset(inherit=False)
        if LocationKey not in dataset.dims:
            continue

        group = node.path.strip("/")
        if group and group not in root:
            raise AppendSchemaError(
                f"Cannot append to '{data_type}': group '{group}' is not in the store"
            )

        stored_group = root[group] if group else root
        stored = {name for name, _ in stored_group.arrays()}
        incoming = {str(name) for name in dataset.variables}
        if stored != incoming:
            raise AppendSchemaError(
                f"Cannot append to '{data_type}': group '{group or '/'}' differs from "
                f"the store. Missing from new data: {sorted(stored - incoming)}. "
                f"Not in store: {sorted(incoming - stored)}"
            )

        for name, array in stored_group.arrays():
            stored_sizes = dict(
                zip(array.metadata.dimension_names or (), array.shape, strict=False)
            )
            for dim, size in dataset[name].sizes.items():
                if dim == LocationKey or stored_sizes.get(dim, size) == size:
                    continue
                raise DimensionSizeError(
                    f"Cannot append to '{data_type}': dimension '{dim}' of "
                    f"'{group}/{name}' has size {size} in the new data but "
                    f"{stored_sizes[dim]} in the store"
                )


def _has_data(repo: ic.Repository) -> bool:
    """Whether the repository holds data on main.

    The repository is created before the first write's transaction, so a write that
    is interrupted leaves an empty repository. That case is a new dataset, not an
    append.
    """
    try:
        root = zarr.open_group(repo.readonly_session("main").store, mode="r")
    except zarr.errors.GroupNotFoundError:
        return False
    return next(root.keys(), None) is not None


class IceChunkDataManager(DataManager):
    def __init__(self):
        super().__init__()

    def list_data_types(self) -> list[str]:
        base_path = geode_config.data_lake.full_base_path
        if not os.path.isdir(base_path):
            return []

        return sorted(
            entry.removesuffix(".icechunk")
            for entry in os.listdir(base_path)
            if entry.endswith(".icechunk")
            and os.path.isdir(os.path.join(base_path, entry))
        )

    def get_file_path(
        self,
        data_type: str,
        sub_type: str | None = None,
        timestamp: datetime | None = None,
    ) -> str:
        return os.path.join(
            geode_config.data_lake.full_base_path,
            f"{data_type}_{sub_type}.icechunk" if sub_type else f"{data_type}.icechunk",
        )

    def get(
        self,
        data_type: str,
        start_time: np.datetime64,
        end_time: np.datetime64,
        filters: list[dict[str, Any]] | None = None,
    ) -> xr.DataTree:

        file_path = self.get_file_path(data_type)

        print("Getting data from file path:", file_path)

        storage = ic.local_filesystem_storage(file_path)
        repo = ic.Repository.open(storage)
        session = repo.readonly_session("main")

        # Inspect group metadata without loading array data.
        raw_tree = xr.open_datatree(
            session.store,
            engine="zarr",
            consolidated=False,
            create_default_indexes=False,
            decode_times=False,
            mask_and_scale=False,
        )

        group_options = {}

        for node in raw_tree.subtree:
            ds = node.to_dataset(inherit=False)
            mask_options = {}

            for name, var in ds.variables.items():
                fill_value = var.attrs.get("_FillValue")
                units = var.attrs.get("units", "")

                # Preserve integer variables and their integer fill values.
                # Leave CF time variables under normal mask/scale decoding.
                if (
                    np.issubdtype(var.dtype, np.integer)
                    and isinstance(fill_value, (int, np.integer))
                    and "scale_factor" not in var.attrs
                    and "add_offset" not in var.attrs
                    and " since " not in units
                ):
                    mask_options[name] = False

            group_options[node.path] = mask_options

        raw_tree.close()

        # Open each group separately so masking options are group-specific.
        datasets = {}

        for group, mask_options in group_options.items():
            datasets[group] = xr.open_dataset(
                session.store,
                engine="zarr",
                group=group.lstrip("/") or None,
                consolidated=False,
                create_default_indexes=False,
                mask_and_scale=mask_options,
            )

        datatree = xr.DataTree.from_dict(datasets)

        datatree = apply(datatree, start_time, end_time, filters=filters)

        return datatree

    def _put(
        self,
        data_type: str,
        data_tree: xr.DataTree,
        sub_type: str | None = None,
        index_update: _IndexUpdate | None = None,
    ) -> None:
        file_path = self.get_file_path(data_type, sub_type)
        os.makedirs(os.path.dirname(file_path), exist_ok=True)

        storage = ic.local_filesystem_storage(file_path)
        repo = ic.Repository.open_or_create(storage)

        if not _has_data(repo):
            if index_update is not None:
                raise ValueError(
                    f"Cannot rewrite the stored index of {data_type}; "
                    "the repository does not exist."
                )

            data_tree = xr.DataTree.from_dict(
                {
                    node.path: _cast_times_to_ms(node.to_dataset(inherit=False))
                    for node in data_tree.subtree
                }
            )

            with (
                _fail_on_unfaithful_times(),
                repo.transaction("main", message=f"Create {data_type}") as store,
            ):
                data_tree.to_zarr(
                    store,
                    mode="w",
                    zarr_format=3,
                    consolidated=False,
                    encoding=_datetime_encoding(data_tree),
                )
            return

        # Rewrite the index tail and append in one commit so the stored index
        # never points at records that were not written.
        with (
            _fail_on_unfaithful_times(),
            repo.transaction("main", message=f"Append to {data_type}") as store,
        ):
            _check_append_schema(store, data_tree, data_type)
            if index_update is not None:
                tail_end = index_update.start + index_update.dataset.sizes[LocationKey]
                index_update.dataset.pipe(_cast_times_to_ms).to_zarr(
                    store,
                    mode="r+",
                    group=TimeIndexKey.split("/")[0],
                    region={LocationKey: slice(index_update.start, tail_end)},
                    consolidated=False,
                )

            for node in data_tree.subtree:
                dataset = _cast_times_to_ms(node.to_dataset(inherit=False))

                if LocationKey not in dataset.dims:
                    continue

                group = node.path.lstrip("/") or None

                dataset.to_zarr(
                    store,
                    mode="a",
                    zarr_format=3,
                    group=group,
                    append_dim=LocationKey,
                    consolidated=False,
                )

    def _open_index(
        self,
        data_type: str,
        sub_type: str | None = None,
    ) -> xr.Dataset | None:
        storage = ic.local_filesystem_storage(self.get_file_path(data_type, sub_type))
        if not ic.Repository.exists(storage):
            return None

        repo = ic.Repository.open(storage)
        if not _has_data(repo):
            return None

        session = repo.readonly_session("main")

        # Index values are never missing; keep integer pointers as integers.
        return xr.open_dataset(
            session.store,
            engine="zarr",
            group=TimeIndexKey.split("/")[0],
            consolidated=False,
            mask_and_scale=False,
        )
