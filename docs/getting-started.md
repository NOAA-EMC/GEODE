# Getting Started

## Requirements

| Need | For |
|------|-----|
| Python 3.11 or newer | Everything |
| A source checkout of GEODE, with submodules | Everything (see note below) |
| NCEPLIBS-bufr, bufr-query (`bufr` Python package), MPI | Ingest only |

Reading data with `geode.get()` needs only the Python dependencies installed
by `pip`. If you only read from an existing lake, skip
[Dependencies for ingest](#dependencies-for-ingest).

!!! note "Install from a source checkout"
    GEODE reads its configuration templates (`configs/geode.yaml`,
    `configs/ncep_dump.yaml`, and `configs/bufr/`) from the repository's
    `configs/` directory, relative to the source tree. Install in editable
    mode (`pip install -e .`) from a clone so those files can be found.

## Install

```bash
git clone --recurse-submodules https://github.com/noaa-emc/geode
cd geode
python -m pip install -e .
```

If you already cloned without submodules:

```bash
git submodule update --init --recursive
```

To also install the development tools (pytest, pytest-cov, ruff):

```bash
python -m pip install -e ".[dev]"
```

Either command installs the `geode` command-line entry point.

### Python dependencies

`pip` installs these from `pyproject.toml`, which is the authoritative list:

| Package | Version | Used for |
|---------|---------|----------|
| `icechunk` | ≥ 2 | Data lake storage |
| `xarray` | ≥ 2025.8.0 | `DataTree` data model |
| `numpy` | ≥ 1.23.4 | Arrays |
| `shapely` | ≥ 2.1.1 | `region` and `geojson` filters |
| `netCDF4` | any | Reading decoded BUFR output |
| `PyYAML` | any | Configuration files |
| `pywis-pubsub` | ≥ 0.12.0 | WIS2 MQTT client |
| `requests` | ≥ 2.32.3 | WIS2 file downloads |
| `scipy` | any | Distance clustering for the `thinning` and `superobbing` filters |
| `wxflow` | ≥ 0.2.0 | Workflow utilities |
| `SQLAlchemy` | any | Reserved for the future catalog database |

Development extras (`.[dev]`): `pytest`, `pytest-cov`, `ruff`.

Notebook extras (`.[notebooks]`): `matplotlib`, `cartopy`, `ipykernel`,
`jupyterlab`, `nbclient`. The container image includes both sets of extras.

Distance mode of the `thinning` and `superobbing` filters uses SciPy's k-d tree. In an
environment without SciPy it falls back to a slower pure-Python search with the same result.

### Dependencies for ingest

The ingestors decode BUFR with
[bufr-query](https://github.com/NOAA-EMC/bufr-query), which is not on PyPI.
You need:

- [NCEPLIBS-bufr](https://github.com/NOAA-EMC/NCEPLIBS-bufr) (v12.3.0 is
  used in the container)
- bufr-query built with its Python bindings, so `import bufr` works
- an MPI library (OpenMPI or your system's MPI)
- the `src/spoc` submodule, which holds the observation builders for NCEP
  dump types
- BUFR tables: either `gettab` from NCEPLIBS-bufr on your `PATH`, or
  `bufr.table_path` set in `geode.yaml`

The easiest way to get all of this is the dev container in `.devcontainer/`
or the CI image `ghcr.io/noaa-emc/geode:latest`. See
[Development](development.md#environment). On an HPC system, load the site's
bufr-query and MPI modules before installing GEODE.

## Create your configuration

GEODE reads its settings from `geode.yaml` in your user configuration
directory:

- `$XDG_CONFIG_HOME/geode/geode.yaml` if `XDG_CONFIG_HOME` is set
- otherwise `~/.config/geode/geode.yaml`

Run `geode admin --list-data-types` to load the configuration. On a fresh
installation, this creates the directory, copies in the template from
`configs/geode.yaml`, and prints

```text
Fresh geode.yaml copied to /home/<user>/.config/geode/geode.yaml. Customize it!
```

and exits. Edit the file and set at least `root_dir`, then run again. GEODE
refuses to start while `root_dir` is empty.

```yaml
root_dir: "~/geode"   # required; your lake and downloads go under here
```

To read from a lake someone else maintains, see
[Pointing to an existing data lake](accessing-data.md#pointing-to-an-existing-data-lake).
Every option is described in [Configuration](configuration.md).

## Check what is in the lake

```bash
geode admin --list-data-types
```

This prints one data type per line, for example `atms_npp`, `iasi_metop-b`,
or `synop`. These are the names you pass to `geode.get()`. An empty result
means the lake has no data yet: [ingest some](ingesting-data.md) or
[point to an existing lake](accessing-data.md#pointing-to-an-existing-data-lake).

## Retrieve observations

```python
import geode

data = geode.get(
    "atms_npp",
    "2026-09-15T03:00:00",
    "2026-09-15T09:00:00",
)
print(data)
```

`data` is an `xarray.DataTree` with groups such as `MetaData` and `ObsValue`,
holding only observations whose `MetaData/dateTime` is in the window.

To subset further, pass filters:

```python
data = geode.get(
    "atms_npp",
    "2026-09-15T03:00:00",
    "2026-09-15T09:00:00",
    filters=[
        {"variables": ["ObsValue/brightnessTemperature"]},
        {"region": "conus"},
        {"thinning": {"grid": 1.0}},
    ],
)
```

## Next steps

- [Accessing Data](accessing-data.md): everything about `geode.get()`
- [Filters](filters.md): every filter and its options
- [Ingesting Data](ingesting-data.md): load NCEP dump or WIS2 data into a lake
- [Development](development.md): tests, linting, and contribution workflow
