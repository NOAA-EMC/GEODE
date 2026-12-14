import netCDF4
import numpy as np
import xarray as xr

from geode.ingest.ingestors.bufr_ingestor import decode_text, repair_strings


def _write(path, raw_values):
    with netCDF4.Dataset(path, "w") as dataset:
        dataset.createDimension("Location", len(raw_values))
        group = dataset.createGroup("MetaData")
        variable = group.createVariable("stationName", str, ("Location",))
        # netCDF4 encodes with _Encoding, so Latin-1 writes the raw bytes unchanged
        variable.setncattr("_Encoding", "latin-1")
        variable[:] = np.array([v.decode("latin-1") for v in raw_values], dtype=object)
        variable.delncattr("_Encoding")


def test_decode_text():
    assert decode_text("Orléans".encode()) == "Orléans"
    assert decode_text(b"SAINT-JEAN-D'ANG\xc3") == "SAINT-JEAN-D'ANG"
    assert decode_text(b"M\xfcnchen") == "München"


def test_repair_strings_fixes_only_invalid_text(tmp_path):
    path = str(tmp_path / "bad.nc")
    _write(path, ["Orléans".encode(), b"STATION NAME CUT AT\xc3", b"M\xfcnchen", b""])

    assert repair_strings(path) == ["/MetaData/stationName"]
    with xr.open_datatree(path) as tree:
        names = tree["MetaData/stationName"].values.tolist()
    assert names == ["Orléans", "STATION NAME CUT AT", "München", ""]


def test_repair_strings_leaves_valid_files(tmp_path):
    path = str(tmp_path / "good.nc")
    _write(path, ["Orléans".encode(), b"KDCA"])
    assert repair_strings(path) == []
