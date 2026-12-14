# GEODE: Geospatial Earth Observation Data Engine

Next-Generation observation ingest, data store, and processing framework.
   
<!-- CC0 1.0 License -->
[![License: CC0-1.0](https://img.shields.io/badge/License-CC0_1.0-lightgrey.svg)](http://creativecommons.org/publicdomain/zero/1.0/)

<!-- Last Commit -->
[![GitHub last commit](https://img.shields.io/github/last-commit/noaa-emc/geode)](https://github.com/noaa-emc/geode/commits/develop)

<!-- GitHub Actions CI/CD -->
[![Python Tests on GitHub CI](https://github.com/noaa-emc/geode/actions/workflows/run_pytests.yaml/badge.svg)](https://github.com/noaa-emc/geode/actions/workflows/run_pytests.yaml)
[![Code Analysis](https://github.com/noaa-emc/geode/actions/workflows/code_analysis.yaml/badge.svg)](https://github.com/noaa-emc/geode/actions/workflows/code_analysis.yaml)
[![Weekly Container Build](https://github.com/noaa-emc/geode/actions/workflows/build-container.yaml/badge.svg)](https://github.com/noaa-emc/geode/actions/workflows/build-container.yaml)

<!-- Code Coverage -->
[![codecov](https://codecov.io/gh/NOAA-EMC/GEODE/branch/develop/graph/badge.svg)](https://codecov.io/gh/NOAA-EMC/GEODE)

## Documentation
See our online documentation page [here](https://noaa-emc.github.io/GEODE/)

## Install

From the repository root:

```bash
python -m pip install -e .
```

To include optional development tools (for testing/linting):

```bash
python -m pip install -e ".[dev]"
```

## Command-line interface

After installation, use the unified `geode` command to run ingest consumers and
admin tasks:

```bash
geode ingest ncep_dump_reader atms 2026-08-01 2026-09-02
geode ingest bufr_tank_reader b002/xx001 2026-11-01 2026-11-05
geode ingest wis2_listener
geode admin --list-ingestors
```

The `admin` subcommand exposes GEODE administrative utilities. For example,
`geode admin --list-ingestors` prints the currently available ingestors.

See [BUFR Tanks](docs/bufr-tanks.md) for how NCEP BUFR tanks are stored.

## Dependencies

- Required runtime dependencies are defined in `pyproject.toml` under `[project].dependencies`
- Optional development dependencies are defined under `[project.optional-dependencies].dev`
- Optional plotting and Jupyter dependencies for the example notebooks are defined under `[project.optional-dependencies].notebooks`

## Run tests

From the repository root:

```bash
python -m pytest test/ -v -s -W error::pytest.PytestUnhandledThreadExceptionWarning
```

To install GEODE for local development and run the test suite in one step:

```bash
bash dev/ush/install_and_test.sh
```

## License

This project is part of NOAA-EMC Ecosystem. 

See LICENSE and DISCLAIMER for details.
