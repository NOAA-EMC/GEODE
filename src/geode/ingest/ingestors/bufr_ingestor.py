import gc
import os
import shutil
import tempfile

import bufr
import netCDF4
import numpy as np
import xarray as xr

from geode.configs.geode_config import geode_config
from geode.ingest.ingestors.base_ingestor import BaseIngestor


def find_table_path() -> str:
    gettab_path = shutil.which("gettab")
    if gettab_path is None:
        raise FileNotFoundError(
            "gettab path could not be found. Please ensure it is installed and in your PATH."
        )
    return os.path.realpath(os.path.join(gettab_path, "..", "..", "tables"))


def decode_text(raw: bytes) -> str:
    """Decode BUFR text that may not be valid UTF-8.

    Fixed-width BUFR fields can cut a multi-byte character in half. Such a trailing
    fragment is dropped. Other text that is not UTF-8 is read as Latin-1.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as error:
        if error.reason == "unexpected end of data":
            return raw[: error.start].decode("utf-8")
        return raw.decode("latin-1")


def repair_strings(file_path: str) -> list[str]:
    """Rewrite string variables that are not valid UTF-8, which netCDF4 cannot read.

    Returns the paths of the variables that were repaired.
    """
    repaired = []
    with netCDF4.Dataset(file_path, "r+") as dataset:
        groups = [dataset]
        while groups:
            group = groups.pop()
            groups.extend(group.groups.values())
            for name, variable in group.variables.items():
                if variable.dtype is not str:
                    continue
                try:
                    variable[...]
                    continue
                except UnicodeDecodeError:
                    pass
                # Latin-1 maps every byte to one character, so the bytes are recoverable
                variable.setncattr("_Encoding", "latin-1")
                values = np.asarray(variable[...], dtype=object)
                variable.delncattr("_Encoding")
                fixed = np.empty(values.shape, dtype=object)
                fixed.ravel()[:] = [
                    decode_text(value.encode("latin-1")) for value in values.ravel()
                ]
                variable[...] = fixed
                repaired.append(f"{group.path.rstrip('/')}/{name}")
    if repaired:
        # Printed directly: wxflow sets the root logger to ERROR on import
        print(f"geode: warning: repaired non-UTF-8 text in {repaired}")
    return repaired


def container_to_xarray(
    container: bufr.DataContainer, description: bufr.encoders.Description
) -> xr.DataTree | dict[xr.DataTree]:
    # Use the NetCDF encoder as a bridge to XArray for now.
    encoder = bufr.encoders.netcdf.Encoder(description)

    cat_map = container.get_category_map()
    if len(cat_map) == 0:
        with tempfile.NamedTemporaryFile(delete=True) as named_temp:
            encoder.encode(container, named_temp.name)
            # Without this, opening the file can segfault in HDF5 while reading string
            # fill values. The underlying cause is not known.
            gc.collect()
            repair_strings(named_temp.name)
            datatree = xr.open_datatree(named_temp.name)
    else:
        datatree = {}
        with tempfile.TemporaryDirectory() as temp_dir:
            file_template = "_".join(["{" + key + "}" for key in cat_map])
            encoder.encode(
                container, os.path.join(temp_dir, f"data_{file_template}.nc")
            )

            # loop through the files in the temporary dir and add them to the datatree
            for file_name in os.listdir(temp_dir):
                if file_name.endswith(".nc"):
                    sub_type = file_name.replace("data_", "").replace(".nc", "")
                    gc.collect()  # see the note above
                    repair_strings(os.path.join(temp_dir, file_name))
                    datatree[sub_type] = xr.open_datatree(
                        os.path.join(temp_dir, file_name)
                    )

    return datatree


class BufrIngestor(BaseIngestor):
    def __init__(self, data_type: str, bufr_yaml: str):
        super().__init__(data_type)
        self.bufr_yaml = os.path.join(geode_config.bufr.map_dir, bufr_yaml)
        self.table_path = geode_config.bufr.table_path or find_table_path()

    def _process(self, file_path: str) -> xr.DataTree | dict[xr.DataTree]:
        container = bufr.Parser(file_path, self.bufr_yaml, self.table_path).parse()
        return container_to_xarray(container, bufr.encoders.Description(self.bufr_yaml))
