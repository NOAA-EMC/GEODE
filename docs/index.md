# GEODE

GEODE (Geospatial Earth Observation Data Engine) ingests Earth observations
from operational sources, stores them in a versioned data lake, and serves
them back as [`xarray.DataTree`](https://docs.xarray.dev/en/stable/user-guide/data-structures.html#datatree)
objects for data assimilation and other workflows.

## What GEODE does

```text
  NCEP dump files ──┐                                    ┌──> geode.get(...)
                    ├──> ingestors ──> Icechunk data lake ┤      + filters
  WIS2 (MQTT) ──────┘                                    └──> xarray.DataTree
```

- **Ingest:** Consumers read observations from NCEP BUFR dump files or from
  the WMO Information System (WIS2) notification feed. Each consumer passes
  files to a registered *ingestor*, which converts BUFR to an
  `xarray.DataTree`.
- **Store:** Ingested data is appended to one
  [Icechunk](https://icechunk.io/) repository per data type, along the
  `Location` dimension.
- **Retrieve:** `geode.get()` returns observations for a time window. Optional
  filters can select variables or channels, restrict the area, sample in time,
  thin, or aggregate into superobservations.

## Where to start

| If you want to…                                  | Read                                      |
|--------------------------------------------------|-------------------------------------------|
| Install GEODE and its dependencies               | [Getting Started](getting-started.md)     |
| Set up `geode.yaml` and the NCEP dump catalog    | [Configuration](configuration.md)         |
| Load NCEP dump or WIS2 data into a lake          | [Ingesting Data](ingesting-data.md)       |
| Pull observations into Python                    | [Accessing Data](accessing-data.md)       |
| Read from a lake someone else maintains          | [Pointing to an existing data lake](accessing-data.md#pointing-to-an-existing-data-lake) |
| Subset, thin, or superob what you retrieve       | [Filters](filters.md)                     |
| Look up a `geode` command option                 | [Command Line](command-line.md)           |
| Contribute code or run the tests                 | [Development](development.md)             |
| Look up a class or function signature            | [API Reference](api/index.md)             |
