# Configuration

GEODE is configured by two YAML files:

| File             | Location                                   | Controls                                   |
|------------------|--------------------------------------------|--------------------------------------------|
| `geode.yaml`     | Your user config directory (see below)     | Working directory, data lake, WIS2, NCEP dump root, BUFR tables |
| `ncep_dump.yaml` | `configs/ncep_dump.yaml` in the repository | Which NCEP dump types exist and where their files live |

Both files are validated strictly. A misspelled or unknown key raises a
`ConfigError` that lists the fields that are allowed. A missing required key
raises `ConfigError: Missing required field '<name>' in config`.

## Where `geode.yaml` lives

GEODE looks for `geode.yaml` in:

1. `$XDG_CONFIG_HOME/geode/geode.yaml`, if `XDG_CONFIG_HOME` is set.
2. Otherwise `~/.config/geode/geode.yaml`.

If the `geode` directory does not exist, GEODE creates it, copies
`configs/geode.yaml` from the repository into it, prints a message, and exits
with status 0 so you can edit the file. If the directory exists but the file
does not, GEODE raises `FileNotFoundError`. If `root_dir` is empty, it raises
`ValueError`.

The configuration is loaded once, when a GEODE module that needs it is first
imported. Restart Python to pick up changes.

!!! note "Tests use a different file"
    When `pytest` is imported, GEODE reads `test/configs/geode.yaml` and
    `test/configs/ncep_dump.yaml` instead of the files above.

## `geode.yaml` reference

### Complete example

```yaml
root_dir: "/lfs/h2/geode"
run_for_num_sec: 180

data_lake:
  type: "icechunk"
  base_dir: "lake"

wis2:
  broker_address: "wis2node.globaldata.nws.noaa.gov"
  broker_port: 443
  use_websockets: true
  topic: "origin/a/wis2/us-noaa-nws/data/core/weather/#"
  download_dir: "downloads"

ncep_dump:
  root_path: "/lfs/h1/ops/prod/com/obsproc/v1.3"

bufr_tank:
  root_path: "/path/to/tanks"

bufr: null
```

The top-level keys `root_dir`, `data_lake`, `wis2`, `ncep_dump`, and `bufr`
must all be present, even when you do not use that part of GEODE. `bufr` may
be `null`. `bufr_tank` may be left out if you do not ingest BUFR tanks.

### Top level

| Key               | Type    | Required | Default | Description |
|-------------------|---------|----------|---------|-------------|
| `root_dir`        | path    | yes      | —       | GEODE's working directory. `~` is expanded and symlinks are resolved. Created if missing. `data_lake.base_dir` and `wis2.download_dir` are relative to it. Must not be empty. |
| `run_for_num_sec` | integer | no       | none    | How long `geode ingest wis2_listener` runs, in seconds, before it disconnects and exits. See the warning below. |
| `data_lake`       | mapping | yes      | —       | Storage backend. See [`data_lake`](#data_lake). |
| `wis2`            | mapping | yes      | —       | WIS2 listener settings. See [`wis2`](#wis2). |
| `ncep_dump`       | mapping | yes      | —       | NCEP dump reader settings. See [`ncep_dump`](#ncep_dump). |
| `bufr_tank`       | mapping | no       | none    | BUFR tank reader settings. See [`bufr_tank`](#bufr_tank). |
| `bufr`            | mapping or `null` | yes | — | BUFR decoding settings. See [`bufr`](#bufr). |

!!! warning "`run_for_num_sec` is effectively required for the WIS2 listener"
    The listener subscribes in a background thread and only waits while
    `run_for_num_sec` is set to a positive value. If it is unset or `0`,
    `geode ingest wis2_listener` returns at once and no messages are
    processed.

### `data_lake`

`data_lake` selects the storage backend with its `type` key. The remaining
keys depend on the type.

```yaml
data_lake:
  type: "icechunk"
  base_dir: "lake"
```

| Key        | Type   | Required | Description |
|------------|--------|----------|-------------|
| `type`     | string | yes      | `icechunk`, `zarr`, or `netcdf`. Use `icechunk`. |
| `base_dir` | path   | yes      | Lake directory, relative to `root_dir`. An absolute path is used as is. |

With `type: icechunk`, each data type is stored as its own Icechunk
repository at `<root_dir>/<base_dir>/<data_type>.icechunk`. Writes go through
Icechunk transactions on the `main` branch. Appends must have the same groups
and variables as the existing store, or they are rejected with
`AppendSchemaError`.

!!! warning "Only `icechunk` is supported end to end"
    The `zarr` and `netcdf` types are accepted by the configuration, but
    their data managers do not implement `geode.get()`. Their `split_by`
    option is not applied yet. Use `icechunk` for any lake you want to read
    from.

    For reference, the configuration accepts these extra keys:

    | Type     | Key          | Required | Default  | Allowed values |
    |----------|--------------|----------|----------|----------------|
    | `zarr`   | `chunk_size` | no       | `5000`   | integer (not used yet) |
    | `zarr`   | `split_by`   | no       | `"none"` | `year`, `month`, `day`, `none` |
    | `netcdf` | `split_by`   | yes      | —        | `year`, `month`, `day` |

### `wis2`

Settings for `geode ingest wis2_listener`, which subscribes to a WIS2 Global
Broker over MQTT and downloads the BUFR files it announces.

| Key              | Type    | Required | Default                                            | Description |
|------------------|---------|----------|----------------------------------------------------|-------------|
| `broker_address` | string  | no       | `wis2node.globaldata.nws.noaa.gov`                 | MQTT broker host name. |
| `broker_port`    | integer | no       | `8883`                                             | Broker port. Use `8883` for MQTT over TLS, `443` for secure WebSockets. |
| `use_websockets` | boolean | no       | `false`                                            | `true` connects with `wss://`, `false` with `ssl://`. |
| `topic`          | string  | no       | `origin/a/wis2/us-noaa-nws/data/core/weather/#`    | MQTT topic to subscribe to. Must end in a wildcard such as `/#`. |
| `download_dir`   | path    | yes      | —                                                  | Where downloaded files are staged, relative to `root_dir`. |

The listener connects as the public WIS2 user (`everyone:everyone`) and
verifies TLS certificates. The template `configs/geode.yaml` uses port 443
with WebSockets, which works through most firewalls.

Files are downloaded to `<root_dir>/<download_dir>/<category>/<subtopic>/`.
Each file is deleted after a matching ingestor processes it. A file with no
matching ingestor is downloaded and left in place. See
[Ingesting Data](ingesting-data.md#supported-wis2-topics) for which topics
are ingested.

### `ncep_dump`

| Key         | Type   | Required | Description |
|-------------|--------|----------|-------------|
| `root_path` | string | yes      | Root of the NCEP dump tree. Files are read from `<root_path>/gdas.YYYYMMDD/<path_template>` (see [`ncep_dump.yaml`](#ncep_dumpyaml-reference)). Used exactly as written: `~` is not expanded and it is not relative to `root_dir`. Set it to `""` if you do not ingest dump files. |

### `bufr_tank`

Settings for `geode ingest bufr_tank_reader`. See [BUFR Tanks](bufr-tanks.md) for how
tanks are stored.

| Key                  | Type    | Required | Default     | Description |
|----------------------|---------|----------|-------------|-------------|
| `root_path`          | string  | yes      | —           | Directory containing the tanks, laid out as `YYYYMMDD/bAAA/xxBBB`. |
| `include_restricted` | boolean | no       | `false`     | Allow tanks marked restricted in `table_a_mapping.yaml`. |
| `allow_unmapped`     | boolean | no       | `false`     | Allow tanks that are not in `table_a_mapping.yaml`, stored under the name `bAAA_xxBBB`. |
| `max_batch_bytes`    | integer | no       | `134217728` | Decode files larger than this in batches of messages, to limit memory. `0` disables batching. |
| `decode_workers`     | integer | no       | `1`         | Decode this many batches at once, in separate processes. Batches are still stored one at a time and in order. Memory grows with each worker; see [BUFR Tanks](bufr-tanks.md#decoding-in-parallel). |

### `bufr`

| Key          | Type | Required | Default | Description |
|--------------|------|----------|---------|-------------|
| `table_path` | path | no       | auto    | Directory of WMO/NCEP BUFR tables used by the BUFR ingestors. If unset, GEODE finds `gettab` on your `PATH` and uses `<gettab dir>/../tables`. |

`bufr: null` is equivalent to an empty mapping and uses the automatic table
lookup.

The BUFR-to-data-tree mapping files used by the WIS2 ingestors (`synop.yaml`,
`temp.yaml`) are read from `configs/bufr/` in the repository and are not
configurable here.

## `ncep_dump.yaml` reference

`configs/ncep_dump.yaml` lists the NCEP dump types that
`geode ingest ncep_dump_reader` knows about and where their files are.

```yaml
hours: ["00", "06", "12", "18"]

data_types:
  - id: atms
    path_template: "{hour}/atmos/gdas.t{hour}z.atms.tm00.bufr_d"
    num_tasks: 24
    batch_days: 15
    aux_file:
      - "atms_beamwidth.txt"
```

### Top level

| Key          | Type            | Required | Default                    | Description |
|--------------|-----------------|----------|----------------------------|-------------|
| `hours`      | list of strings | no       | `["00", "06", "12", "18"]` | Analysis cycles to read each day. Each value is substituted for `{hour}` in `path_template`. |
| `data_types` | list            | yes      | —                          | One entry per dump type. See below. |

### `data_types` entries

| Key             | Type            | Required | Default | Description |
|-----------------|-----------------|----------|---------|-------------|
| `id`            | string          | yes      | —       | Dump identifier. This is the `dump_id` argument to `geode ingest ncep_dump_reader`, and it selects the ingestor registered as `ncep_dump/<id>`. |
| `path_template` | string          | yes      | —       | File path relative to `<root_path>/gdas.YYYYMMDD/`. `{hour}` is replaced with each value from `hours`. |
| `aux_file`      | list of strings | no       | `[]`    | Auxiliary files the ingestor needs. Each is copied from `src/spoc/dump/aux/` into the current working directory before ingest, unless already present. |
| `num_tasks`     | integer         | no       | `1`     | Planned MPI task count for this type. Recorded for batch job setup; not read by the `geode` command. |
| `batch_days`    | integer         | no       | `1`     | Planned days per batch job. Recorded for batch job setup; not read by the `geode` command. |
| `memory`        | string          | no       | none    | Planned memory request, such as `128G`. Recorded for batch job setup; not read by the `geode` command. |

Each `path_template` may only use `{hour}`. Any other placeholder raises
`KeyError` when files for that type are resolved.

### Example: resolved paths

With `root_path: /data/dump`, the `atms` entry above, and a run for
2026-08-01, the reader looks for:

```text
/data/dump/gdas.20260801/00/atmos/gdas.t00z.atms.tm00.bufr_d
/data/dump/gdas.20260801/06/atmos/gdas.t06z.atms.tm00.bufr_d
/data/dump/gdas.20260801/12/atmos/gdas.t12z.atms.tm00.bufr_d
/data/dump/gdas.20260801/18/atmos/gdas.t18z.atms.tm00.bufr_d
```

## Inspect the schema from Python

Both configuration classes can print their own schema, including defaults
and nested choices:

```bash
python -m geode.configs.geode_config
python -m geode.configs.ncep_dump_config
```

The loaded settings are available as module-level singletons:

```python
from geode.configs.geode_config import geode_config

print(geode_config.root_dir)
print(geode_config.data_lake.type, geode_config.data_lake.full_base_path)
print(geode_config.to_dict())
```
