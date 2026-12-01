# API Reference Overview

These pages are generated from the docstrings and source of the `geode`
package in `src/geode`. For task-oriented explanations, start with the
[User Guide](../accessing-data.md).

## Modules

- [Core API](core.md): `geode.get()`, the public retrieval function
- [Configuration](configuration.md): configuration field types and the `geode.yaml` and `ncep_dump.yaml` schemas
- [Data Access](data.md): storage backends (data managers)
- [Filters](filters.md): retrieval filters and how they are applied
- [Ingest & Listeners](ingest.md): consumers, ingestors, and the ingestor registry
- [Models](models.md): shared SQLAlchemy base

## Public interface

The supported user-facing interface is:

- `geode.get()` (also `geode.client.get()`)
- the filter dictionaries accepted by `geode.get()`, documented in [Filters](../filters.md)
- the `geode` command, documented in [Command Line](../command-line.md)
- `geode.yaml` and `ncep_dump.yaml`, documented in [Configuration](../configuration.md)

Other modules are internal and may change between versions.
