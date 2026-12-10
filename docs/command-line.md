# Command Line

Installing GEODE adds a `geode` command with two subcommands:

```text
geode ingest ncep_dump_reader <dump_id> <start_date> <end_date>
geode ingest bufr_tank_reader <tank_id> <start_date> <end_date>
geode ingest wis2_listener
geode admin [--list-ingestors] [--list-data-types] [--list-bufr-tank-datasets]
```

`geode --help`, `geode ingest --help`, and so on print usage for each level.
The command can also be run as `python -m geode.cli`.

All subcommands read `geode.yaml` (see [Configuration](configuration.md)).
On the very first run GEODE creates that file from the template and exits,
so run the command again after editing it.

The exit status is 0 on success and 2 for a usage error such as a missing
argument or a bad date. Errors during ingest are raised as Python exceptions
with a traceback.

## `geode ingest ncep_dump_reader`

Ingest NCEP BUFR dump files for a dump type and a range of days.

```bash
geode ingest ncep_dump_reader <dump_id> <start_date> <end_date>
```

| Argument     | Description |
|--------------|-------------|
| `dump_id`    | Dump type `id` from `configs/ncep_dump.yaml`, for example `atms`, `amsua`, `cris`, `iasi`, or `radiosonde`. |
| `start_date` | First day, `YYYY-MM-DD`. Interpreted as 00:00 UTC. |
| `end_date`   | Last day, `YYYY-MM-DD`. **Inclusive.** |

Dates must be exactly `YYYY-MM-DD`. Values such as `2026-8-1` or
`20260801` are rejected:

```text
geode ingest ncep_dump_reader: error: argument start_date: invalid date '20260801': expected YYYY-MM-DD
```

Example:

```bash
geode ingest ncep_dump_reader atms 2026-08-01 2026-09-02
```

Reads `<ncep_dump.root_path>/gdas.YYYYMMDD/<path_template>` for each day and
each cycle in `hours`. Auxiliary files are staged into the current directory.
May be launched under MPI. Details: [Ingesting Data](ingesting-data.md#ncep-dump-files).

## `geode ingest bufr_tank_reader`

Ingest an NCEP BUFR tank for a range of UTC days.

```bash
geode ingest bufr_tank_reader <tank_id> <start_date> <end_date>
```

| Argument     | Description |
|--------------|-------------|
| `tank_id`    | Tank ID, `bAAA/xxBBB`, for example `b002/xx001`. |
| `start_date` | First day, `YYYY-MM-DD`, UTC. |
| `end_date`   | Last day, `YYYY-MM-DD`, UTC. **Inclusive.** |

Example:

```bash
geode ingest bufr_tank_reader b002/xx001 2026-11-01 2026-11-05
```

The command prints the tank and its dataset name. Days with no file for the tank are
skipped. Restricted and unmapped tanks exit with status 1 and an error message unless
they are allowed in the [configuration](configuration.md#bufr_tank). Details:
[BUFR Tanks](bufr-tanks.md).

## `geode ingest wis2_listener`

Subscribe to the WIS2 broker, download announced BUFR files, and ingest those
with a registered ingestor.

```bash
geode ingest wis2_listener
```

Takes no arguments. Broker, port, transport, topic, and download directory
come from the `wis2` section of `geode.yaml`. Runs for `run_for_num_sec`
seconds and then exits. Details:
[Ingesting Data](ingesting-data.md#wis2-listener).

## `geode admin`

Administrative queries.

```bash
geode admin [--list-ingestors] [--list-data-types] [--list-bufr-tank-datasets]
```

| Option              | Description |
|---------------------|-------------|
| `--list-ingestors`  | Print the ID of every registered ingestor, one per line. |
| `--list-data-types` | Print every data type in the configured lake, one per line, sorted. These are the names accepted by `geode.get()`. |
| `--list-bufr-tank-datasets` | Print every known BUFR tank with its dataset, format, and restriction. |

Options may be given together; output follows the order above. With no
options, `geode admin` prints nothing.

```bash
$ geode admin --list-data-types
atms_n20
atms_npp
synop
```

`--list-ingestors` imports the ingestors, which needs the `bufr` package.
`--list-data-types` only lists the lake directory and needs nothing beyond a
base install.
