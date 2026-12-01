# Development

This page covers how to set up a development environment, the checks every
change must pass, and the conventions used in the repository.

## Environment

### Option 1: dev container (recommended)

The repository ships a [dev container](https://containers.dev/) in
`.devcontainer/`. It is based on `python:3.12` and builds NCEPLIBS-bufr,
bufr-query, and OpenMPI, so ingest works out of the box.

1. Open the repository in VS Code with the Dev Containers extension.
2. Choose **Reopen in Container**.
3. The container runs `git submodule update --init --recursive` when it is
   created.
4. Install GEODE in editable mode:

    ```bash
    python -m pip install -e ".[dev]"
    ```

CI runs the tests in the prebuilt image `ghcr.io/noaa-emc/geode:latest`,
built weekly from `.devcontainer/Dockerfile_CI`. You can pull the same image
to reproduce a CI failure locally.

### Option 2: local install

```bash
git clone --recurse-submodules https://github.com/noaa-emc/geode
cd geode
python -m pip install -e ".[dev]"
```

Retrieval, filters, and configuration can be developed and tested this way.
Ingest code and its tests also need the BUFR stack described in
[Getting Started](getting-started.md#dependencies-for-ingest).

## Checks

Every pull request runs these checks. Run them locally before pushing.

| Check | Command | Fails CI |
|-------|---------|--------------|
| Formatting | `ruff format --check src/geode test` | yes |
| Lint | `ruff check src/geode test` | yes |
| Tests | `python -m pytest test/ -v -s -W error::pytest.PytestUnhandledThreadExceptionWarning` | yes |
| Package build | `python -m build && twine check dist/*` | yes |
| Type check | `mypy src/geode test` | no (reported as a warning) |
| Security scan | `bandit -r . -ll -x test` | no (`continue-on-error`) |
| Dependency audit | `pip-audit` | no (`continue-on-error`) |

To fix formatting automatically, run `ruff format src/geode test`.

Run one test file while iterating:

```bash
python -m pytest test/test_get.py -q
```

`install_and_test.sh` installs GEODE with `--user` and runs the full suite:

```bash
bash dev/ush/install_and_test.sh
```

CI also uploads test coverage to Codecov.

### Test configuration

When `pytest` is imported, GEODE switches to `test/configs/geode.yaml` and
`test/configs/ncep_dump.yaml`. The test lake lives under `/tmp/geode_test/`.
Your own `~/.config/geode/geode.yaml` is never read or changed by the tests.

### Writing tests

- Add or update tests for any change to ingest parsing, data tree layout,
  storage round trips, time-window boundaries, filters, or retrieval.
- Keep tests deterministic. Seed any randomness.
- Mock external services such as the WIS2 broker and HTTP downloads. Tests
  must not depend on live network access.
- Never commit observation data files (`.nc`, `.bin`, `.bufr`). Build small
  synthetic data in the test or a fixture.

## Branches and pull requests

- **Base branch:** open pull requests against `develop`.
- **Branch names:** branches must start with `feature/`, `bugfix/`,
  `hotfix/`, or `release/`. A check rejects other names when the branch is
  pushed.

    ```bash
    git switch -c feature/region-filter-buffer develop
    ```

- **Commits:** use [Conventional Commits](https://www.conventionalcommits.org/)
  prefixes (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `perf:`). Keep
  each commit to one purpose.
- **Review:** new pull requests are labelled `needs review`, assigned to the
  author, and sent to the core reviewers automatically.

## Code conventions

- **Layout:** configuration classes go in `src/geode/configs`, consumers and
  ingestors in `src/geode/ingest`, storage in `src/geode/data/manager`, and
  filters in `src/geode/data/filter`. Keep source-specific parsing out of
  storage and retrieval code.
- **Configuration, not constants:** paths, lake settings, and ingest options
  belong in YAML and the configuration classes. Never hard-code operational
  paths or credentials.
- **Data layout:** observation nodes use the `Location` dimension and
  `MetaData/dateTime`, `MetaData/latitude`, `MetaData/longitude`. Preserve
  values, units, dimensions, timestamps, and missing-value conventions when
  converting data.
- **Storage:** write to Icechunk only through repository transactions. Never
  edit Zarr metadata on disk directly.
- **Scale:** avoid reading whole observation sets into memory when a slice or
  stream will do.
- **Errors:** validate inputs at the boundary and raise clear exceptions.
  Never drop data silently.
- **Docstrings:** use Google style. The API reference is generated from them.

### Adding a filter

1. Create `src/geode/data/filter/<name>.py` with a class registered by
   `@register_filter("<name>")`.
2. Subclass `AndFilter` and implement `apply(datatree)` for filters that
   transform or subset the data. Subclass `OrFilter` and implement
   `make_mask(datatree)` for spatial filters whose masks are ORed together.
3. Implement the classmethod `_validate(arg)`. Call
   `cls._validation_error(msg)` for bad input so users get a
   `ValidationError`.
4. Import the module in `src/geode/data/filter/__init__.py`.
5. Add tests and document the filter in `docs/filters.md`.

### Adding an ingestor

See [Ingesting Data](ingesting-data.md#adding-a-new-ingestor).

## Documentation

The documentation is built with [MkDocs](https://www.mkdocs.org/) and the
Material theme from the Markdown files in `docs/`. The API reference pages
in `docs/api/` are generated from docstrings by mkdocstrings.

Preview locally:

```bash
python -m pip install mkdocs-material "mkdocstrings[python]"
mkdocs serve -f mkdocs.yaml
```

Build with strict checking, which fails on broken links:

```bash
mkdocs build --strict -f mkdocs.yaml
```

Every push to `develop` publishes the site to GitHub Pages. New pages must be
added to `nav` in `mkdocs.yaml`.

Update the docs in the same pull request as any change to:

- `geode.get()` arguments or behaviour
- filters or their options
- `geode.yaml` or `ncep_dump.yaml` fields
- `geode` command-line options
- supported ingestors or data sources

## Utility scripts

| Path | Purpose |
|------|---------|
| `dev/ush/install_and_test.sh` | Install GEODE and run the test suite. |
| `dev/ush/icechunk2ioda.py` | Convert one time window of a lake data type to an IODA NetCDF file. |
| `dev/bundle/` | CMake bundle that builds JEDI OOPS and IODA for the container. |
