# Accessing Data

Observations are read from the lake with one function, `geode.get()`. It
returns an `xarray.DataTree` holding the observations for a time window,
optionally reduced by [filters](filters.md).

## `geode.get()`

```python
geode.get(
    data_type: str,
    start_time: datetime | numpy.datetime64 | str,
    end_time: datetime | numpy.datetime64 | str,
    filters: list[dict] | None = None,
) -> xarray.DataTree
```

| Argument     | Description |
|--------------|-------------|
| `data_type`  | Name of the data type to read, such as `atms_npp`, `iasi_metop-b`, or `synop`. Run `geode admin --list-data-types` to see what the lake holds. |
| `start_time` | Start of the window, **inclusive**. |
| `end_time`   | End of the window, **exclusive**. |
| `filters`    | Optional list of filter dictionaries. See [Filters](filters.md). |

`get` is also available as `geode.client.get`. `import geode` is cheap: the
configuration and storage backend load on the first call to `geode.get`.

### Time arguments

Each time may be given as:

- a `datetime.datetime`
- a `numpy.datetime64`
- an ISO 8601 string accepted by `datetime.fromisoformat`, such as
  `"2026-09-15"`, `"2026-09-15T03:00:00"`, or `"2026-09-15 03:00"`

Anything else raises `ValueError: Invalid time format`.

Times are compared with `MetaData/dateTime` in the stored data, which is UTC.
Pass naive times (no `tzinfo`, no `Z` or `+00:00` suffix) that are already in
UTC.

An observation is returned when `start_time <= MetaData/dateTime < end_time`.
Back-to-back windows such as 03Z–09Z and 09Z–15Z therefore never return the
same observation twice.

```python
from datetime import datetime
import numpy as np
import geode

# All three calls request the same window.
geode.get("atms_npp", "2026-09-15T03:00:00", "2026-09-15T09:00:00")
geode.get("atms_npp", datetime(2026, 9, 15, 3), datetime(2026, 9, 15, 9))
geode.get(
    "atms_npp",
    np.datetime64("2026-09-15T03:00:00"),
    np.datetime64("2026-09-15T09:00:00"),
)
```

### What you get back

The result mirrors the stored layout, which follows the IODA convention:

```text
<xarray.DataTree>
Group: /
│   Dimensions:  (Location: 182340, Channel: 22)
│   Coordinates:
│     * Channel  (Channel) int32 1 2 3 ... 22
│   Attributes:
│       is_sorted: True
├── Group: /MetaData
│       dateTime, latitude, longitude, satelliteIdentifier, ...
└── Group: /ObsValue
        brightnessTemperature  (Location, Channel) float32 ...
```

- **`Location`** is the observation dimension. Every filter and the time
  window select along it.
- **`Channel`** exists for multi-channel instruments and can be subset with
  the [`channels`](filters.md#channels) filter.
- **`MetaData/dateTime`**, **`MetaData/latitude`**, and
  **`MetaData/longitude`** are always present. They are needed for time and
  spatial filtering.
- The root attribute **`is_sorted`** is `True` when the data is stored in time
  order. GEODE then uses a binary search for the time window instead of
  scanning every timestamp.

Groups and variable names depend on the data type. Print the result, or call
`geode.get` with a short window, to see what a data type contains.

Integer variables keep their integer dtype and fill value. They are not
converted to floating point with `NaN`.

An empty window returns a tree with `Location` of length 0, not an error.

### Data type names

Each data type is stored as one Icechunk repository at
`<root_dir>/<base_dir>/<data_type>.icechunk`. The name is set during ingest:

- An ingestor writes to its own data type, such as `synop`.
- An ingestor that splits its input into categories (for example by
  satellite) writes `<data_type>_<category>`, such as `atms_npp`,
  `atms_n20`, or `iasi_metop-b`.

```bash
$ geode admin --list-data-types
atms_n20
atms_npp
iasi_metop-b
synop
```

### Errors

| Situation | Error |
|-----------|-------|
| `data_type` does not exist in the lake | Icechunk error opening `<data_type>.icechunk` |
| Bad time value | `ValueError: Invalid time format: ...` |
| Unknown filter name | `ValueError: Unknown filter: <name>` |
| Invalid filter options | `geode.data.filter.base.ValidationError: <FilterClass>: <reason>` |

Each call prints `Getting data from file path: <path>` to standard output so
you can confirm which repository was read.

## Pointing to an existing data lake

You do not need to ingest anything to read data. If someone else maintains a
lake, point your configuration at it.

### Known shared lakes

| System | Lake directory (`base_dir`) | Contents | Status |
|--------|-----------------------------|----------|--------|
| Ursa | `/scratch3/NCEPDEV/da/Hyundeok.Choi/geode_tmp/lake` | `atms_n20`, `atms_n21`, `atms_npp`, `cris_n20`, `cris_n21`, `iasi_metop-b`, `iasi_metop-c`, `radiosonde` | Temporary, for testing |

!!! warning "Temporary lake"
    The Ursa lake is on scratch space and is for development and testing. Its
    contents and location may change without notice, and scratch purge
    policies apply. Do not depend on it for production work.

Ready-to-use `geode.yaml` for the Ursa lake:

```yaml
root_dir: "~/geode"
run_for_num_sec: 180

data_lake:
  type: "icechunk"
  base_dir: "/scratch3/NCEPDEV/da/Hyundeok.Choi/geode_tmp/lake"

wis2:
  download_dir: "downloads"

ncep_dump:
  root_path: ""

bufr: null
```

The steps below explain each part, and apply to any lake.

### 1. Find the lake directory

A lake directory holds one `*.icechunk` directory per data type:

```text
/path/to/shared/lake/
├── atms_n20.icechunk/
├── atms_npp.icechunk/
├── iasi_metop-b.icechunk/
└── synop.icechunk/
```

Ask the maintainer of the lake for its path.

### 2. Set `data_lake` in your `geode.yaml`

Keep `root_dir` as your own writable directory and give `base_dir` as an
absolute path to the shared lake. An absolute `base_dir` overrides `root_dir`.

```yaml
root_dir: "~/geode"            # yours; GEODE may create it

data_lake:
  type: "icechunk"
  base_dir: "/path/to/shared/lake"

wis2:
  download_dir: "downloads"

ncep_dump:
  root_path: ""

bufr: null
```

You could instead set `root_dir` to the lake's parent and `base_dir` to the
lake's directory name. GEODE creates `root_dir` if it is missing, so it must
be a path you can write to or one that already exists.

### 3. Check the connection

```bash
geode admin --list-data-types
```

```python
import geode

data = geode.get("atms_npp", "2026-09-15T03:00:00", "2026-09-15T09:00:00")
```

### Read-only access is enough

`geode.get` and `geode admin --list-data-types` only read from the lake. They
open a read-only session on the repository's `main` branch. You need read
permission on the lake directory, but not write permission.

Each read sees the latest commit on `main` at the moment the repository is
opened. Ingest commits writes as transactions, so you never see a partly
written append.

!!! warning "Do not ingest into a lake you do not own"
    Anyone who runs `geode ingest` writes to whatever lake their
    `geode.yaml` names. Point ingest at a lake only if you are responsible
    for it.

### Switching between lakes

GEODE reads `geode.yaml` from `$XDG_CONFIG_HOME/geode/`. To keep several
configurations, put each one in its own directory and select it with
`XDG_CONFIG_HOME`:

```bash
# ~/geode-configs/ops/geode/geode.yaml   -> operational lake
# ~/geode-configs/dev/geode/geode.yaml   -> your development lake

XDG_CONFIG_HOME=~/geode-configs/ops geode admin --list-data-types
XDG_CONFIG_HOME=~/geode-configs/dev python my_script.py
```

`XDG_CONFIG_HOME` must be set before GEODE is first imported.
