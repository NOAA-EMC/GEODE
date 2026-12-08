# Ingesting Data

Ingest reads observations from a source, converts them to an
`xarray.DataTree`, and appends them to the lake. Three sources are supported:

| Source | Command | Typical use |
|--------|---------|-------------|
| NCEP BUFR dump files on disk | `geode ingest ncep_dump_reader` | Backfilling a date range of GDAS dumps |
| NCEP BUFR tanks on disk | `geode ingest bufr_tank_reader` | Daily tank files; see [BUFR Tanks](bufr-tanks.md) |
| WIS2 Global Broker (MQTT) | `geode ingest wis2_listener` | Near-real-time WMO surface and upper-air data |

## How ingest works

```text
consumer ──(file path)──> ingestor ──(DataTree)──> data manager ──> <lake>/<data_type>.icechunk
```

- A **consumer** finds input files: the dump reader from the dump catalog,
  the WIS2 listener from broker notifications.
- It looks up the **ingestor** registered for that input, for example
  `ncep_dump/atms` or `wis2/surface-based-observations/synop`. Inputs with no
  registered ingestor are skipped and the consumer prints
  `[-] No ingestor found for ID: <id>`.
- The ingestor decodes the BUFR file and returns one data tree, or one per
  category (for example one per satellite).
- The **data manager** writes each tree to `<data_type>.icechunk`, or
  `<data_type>_<category>.icechunk`, in one Icechunk transaction on `main`.
  The first write creates the repository. Later writes append along
  `Location`.

### Rules the lake enforces

- **Variable checks on append.** Each incoming group with a `Location`
  dimension must already exist and contain the same variable names as stored,
  or `AppendSchemaError` is raised before writing. Entirely omitted stored
  groups are not checked; callers must include all observation groups to
  keep their `Location` dimensions aligned.
- **Complete dimensions.** A data tree whose variables have unnamed (`dim_N`)
  dimensions is skipped with
  `[SKIP] Skipping category '<name>' - missing dimension data.`
- **Atomic writes.** Each append is one transaction. An interrupted ingest
  leaves the previous commit intact.
- **No de-duplication.** Ingesting the same file twice stores its
  observations twice. Keep track of what has been ingested.

## Before you ingest

1. Install the BUFR tooling described in
   [Getting Started](getting-started.md#dependencies-for-ingest).
2. Set `root_dir` and `data_lake` in `geode.yaml`. The lake is written at
   `<root_dir>/<base_dir>`. See [Configuration](configuration.md).
3. Make sure you own that lake. Do not ingest into a shared lake you do not
   maintain.

List the ingestors available in your installation:

```bash
$ geode admin --list-ingestors
ncep_dump/atms
ncep_dump/mhs
ncep_dump/iasi
ncep_dump/cris
ncep_dump/radiosonde
ncep_dump/amsua
wis2/surface-based-observations/synop
wis2/surface-based-observations/temp
```

## NCEP dump files

```bash
geode ingest ncep_dump_reader <dump_id> <start_date> <end_date>
```

| Argument     | Description |
|--------------|-------------|
| `dump_id`    | An `id` from `configs/ncep_dump.yaml`, such as `atms`. |
| `start_date` | First day to ingest, `YYYY-MM-DD`, UTC. |
| `end_date`   | Last day to ingest, `YYYY-MM-DD`, UTC. **Inclusive.** |

```bash
geode ingest ncep_dump_reader atms 2026-08-01 2026-08-31
```

For each day from `start_date` to `end_date`, and each cycle in `hours`, the
reader builds a path from `ncep_dump.root_path` and the type's
`path_template`:

```text
<root_path>/gdas.YYYYMMDD/<path_template with {hour}>
```

It then ingests the files in date and cycle order.

### Supported dump types

A dump type can be ingested only if it has both an entry in
`configs/ncep_dump.yaml` and a registered ingestor:

| `dump_id`    | Ingestor |
|--------------|----------|
| `atms`       | `ncep_dump/atms` |
| `amsua`      | `ncep_dump/amsua` |
| `cris`       | `ncep_dump/cris` |
| `iasi`       | `ncep_dump/iasi` |
| `radiosonde` | `ncep_dump/radiosonde` |

Satellite ingestors split their output by platform, so one dump type
produces several data types named `<dump_id>_<category>`, such as `atms_npp`,
`atms_n20`, or `iasi_metop-b`.

The catalog also lists `surface_obs`, `ssmis`, `seviri_asr`, `seviri_csr`,
`ascat`, `viirs`, `avhrr`, and `aircraft`. These have no ingestor yet: the
reader prints `No ingestor found` and writes nothing. `mhs` has an ingestor
but no catalog entry, so `geode ingest ncep_dump_reader mhs` fails with
`ValueError: No path template found for BUFR dump ID: mhs`.

The categories come from the observation builders in the `src/spoc`
submodule. Run `geode admin --list-data-types` after an ingest to see the
exact names.

### Auxiliary files

Some dump types need extra input files, listed under `aux_file` in the
catalog (for example `atms_beamwidth.txt` for `atms`). Before reading any
data, the reader copies each one from `src/spoc/dump/aux/` into the **current
working directory**, unless a file with that name is already there. Run the
command from a writable scratch directory.

### Running under MPI

The dump reader initialises MPI through the `bufr` package, and the
observation builders decode in parallel across MPI ranks. Rank 0 gathers the
result and writes it to the lake. You can run it serially or with an MPI
launcher:

```bash
mpiexec -n 24 geode ingest ncep_dump_reader atms 2026-08-01 2026-08-15
```

The `num_tasks`, `batch_days`, and `memory` values in `ncep_dump.yaml` record
the task count, days per job, and memory that work well for each type when
you split a long backfill into batch jobs. The `geode` command does not read
them.

### Example: backfilling a month on an HPC system

```bash
#!/bin/bash
#SBATCH --ntasks=24
#SBATCH --time=06:00:00
set -euo pipefail

cd "${SLURM_SUBMIT_DIR}/work"     # aux files are staged here
srun geode ingest ncep_dump_reader atms 2026-08-01 2026-08-15
```

Submit the second half of the month (`2026-08-16` to `2026-08-31`) only after
the first job finishes. Appends to the same data type must not run at the
same time.

## WIS2 listener

```bash
geode ingest wis2_listener
```

The listener connects to the broker in the `wis2` section of `geode.yaml`,
subscribes to `wis2.topic`, and handles each notification:

1. Reads the download link from the WIS2 notification message: the first
   `links` entry with `rel` of `canonical` or `update` and type
   `application/bufr`.
2. Downloads the file to
   `<root_dir>/<download_dir>/<category>/<subtopic>/<file>`, for example
   `.../downloads/surface-based-observations/synop/<file>`. The file is
   streamed to disk and renamed into place only when complete.
3. Looks up the ingestor `wis2/<category>/<subtopic>` using the last two
   parts of the MQTT topic.
4. If one exists, ingests the file and deletes it. Otherwise the file is left
   in the download directory.

### Supported WIS2 topics

| Topic ends with | Ingestor | Data type | BUFR mapping |
|-----------------|----------|-----------|--------------|
| `surface-based-observations/synop` | `wis2/surface-based-observations/synop` | `synop` | `configs/bufr/synop.yaml` |
| `surface-based-observations/temp` | `wis2/surface-based-observations/temp` | `temp` | `configs/bufr/temp.yaml` |

These ingestors decode BUFR with WMO tables from `bufr.table_path`, or from
the tables next to `gettab` on your `PATH` when that is unset.

### How long it runs

The listener runs for `run_for_num_sec` seconds, then disconnects and exits.
To ingest continuously, run it from a scheduler or a loop:

```bash
while true; do geode ingest wis2_listener; done
```

!!! warning
    If `run_for_num_sec` is unset or `0`, the listener returns immediately
    without processing any messages.

Network errors during a download are printed (`[-] Network error ...`) and
that notification is skipped. The listener keeps running.

## Checking what was ingested

```bash
geode admin --list-data-types
```

```python
import geode
data = geode.get("atms_npp", "2026-08-01", "2026-08-02")
print(data["MetaData/dateTime"].min().values, data["MetaData/dateTime"].max().values)
```

## Adding a new ingestor

Ingestors register themselves by ID with a decorator. The ID is what a
consumer looks up: `ncep_dump/<dump_id>` or `wis2/<category>/<subtopic>`.

**WIS2 BUFR source** — write a BUFR mapping YAML in `configs/bufr/` and
register a `BufrIngestor`:

```python
# src/geode/ingest/ingestors/wis2.py
from geode.ingest.ingestors import register
from geode.ingest.ingestors.bufr_ingestor import BufrIngestor


# Illustrative: register a new WIS2 subtopic with its own mapping file.
@register("wis2/surface-based-observations/ship")
class ShipIngestor(BufrIngestor):
    def __init__(self):
        super().__init__("ship", "ship.yaml")
```

**NCEP dump type** — add a catalog entry to `configs/ncep_dump.yaml` and
register an `ObsBuilderIngestor` that wraps a SPOC observation builder:

```python
# src/geode/ingest/ingestors/ncep_dump.py
# Illustrative: substitute the SPOC builder for your dump type.
@register("ncep_dump/ssmis")
class SsmisIngestor(ObsBuilderIngestor):
    def __init__(self):
        from spoc.dump.scripts.atmosphere.radiance_ssmis import SsmisObsBuilder

        super().__init__("ssmis", SsmisObsBuilder())
```

`ObsBuilderIngestor` marks its output as time-sorted (`is_sorted=True`) and
promotes `dateTime`, `latitude`, and `longitude` to coordinates. Pass
`is_sorted=False` if your builder does not produce time-ordered data.

For any other format, subclass `BaseIngestor` and implement
`_process(file_path)` to return an `xarray.DataTree`, or a dictionary of them
keyed by category. Every node with observations must use a `Location`
dimension and include `MetaData/dateTime`, `MetaData/latitude`, and
`MetaData/longitude`.

Import the new module in `src/geode/ingest/ingestors/__init__.py` if it is a
new file, and add tests that cover parsing, the data tree layout, and an
ingest-then-`get` round trip. See [Development](development.md).
