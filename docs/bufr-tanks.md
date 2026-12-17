# BUFR Tanks

GEODE can ingest NCEP BUFR tanks, the daily files laid out as
`{root_path}/YYYYMMDD/bAAA/xxBBB`, where `AAA` is the BUFR data category and `BBB`
is the local subcategory.

Tanks are ingested with `geode ingest bufr_tank_reader`. See
[Command Line](command-line.md#geode-ingest-bufr_tank_reader) for usage and
[Configuration](configuration.md#bufr_tank) for settings.

## From tank to dataset

Three sets of files decide how a tank is stored:

| File | Purpose |
|---|---|
| `configs/bufr/table_a_mapping.yaml` | Maps each tank to a dataset name, format, and restricted flag |
| `tank/config/bAAA_xxBBB.yaml` in SPOC (`src/spoc`) | The `bufr-query` mapping that decodes the tank |
| `configs/bufr/dataset_splits.yaml` | Optional grouping of a dataset's observations by the value of a variable |
| `configs/bufr/satellite_names.yaml` | Names for datasets split by satellite |

Many tanks can share one dataset. Datasets may also be stored under a longer name:

- Satellite tanks are split by satellite, stored as `<dataset>_<name>`, for example
  `radiance_atms_npp`. Names come from `configs/bufr/satellite_names.yaml`, keyed by WMO
  Common Code Table C-5 satellite ID. A satellite that is not listed keeps its number, for
  example `radiance_atms_227`. Datasets that already name their satellite, such as
  `marine_altimeter_jason3`, are not split.
- Datasets listed in `dataset_splits.yaml` are stored as `<dataset>_<group>`. GNSS-RO
  uses this to split by mission, for example `gnssro_bending_angle_spire`. An ID that is
  not listed goes to a group named `other`, so no observations are lost.

Restricted tanks are refused unless `bufr_tank.include_restricted` is set.

## How repeated data is stored

GEODE appends new data along the `Location` dimension, so any other dimension must keep
the same size from file to file. BUFR sequences that repeat a variable number of times
would break that, so each repeated sequence in a tank is stored in one of these ways:

| Sequence | Stored as |
|---|---|
| One vertical or long variable-length sequence | One row per element, using `group_by_variable`. Rows with no values are removed |
| Channels | A dimension |
| Other repeated sequences, such as cloud layers or wind periods | A dimension of fixed size, such as `cloudAmount(Location, CloudLayer)` |
| A fixed sequence nested inside a fixed sequence | One dimension per parent element, such as `Avhrchn1` to `Avhrchn7` |
| Short lists in a dataset with a tank grouped by levels | Numbered variables, such as `cloudAmount1`, `cloudAmount2` |
| Single-value sequences, such as receipt time and bulletin | The first element |
| Raw report text, for tanks without levels | Joined into `MetaData/rawReport` |
| Raw report text, for tanks with levels | Not stored |
| Source file names | Not stored |

A dimension of fixed size is read with a `{1-N}` filter on its path and on every query
inside it, such as `*/CLDSQ1{1-14}/CLAM`. bufr-query then gives it exactly N elements in
every file: shorter sequences are padded with missing values and longer ones are cut at
N. N is the count from the BUFR table for a fixed-length sequence. For a variable-length
one it is twice the largest count seen in sample data (SPOC's
`tank/aux/bufr_tank_sequence_sizes.yaml`), and at least 4. Every tank in a dataset uses
the same N. Elements past N are not stored, and numbered variables have the same kind of
limit.

In a file whose data does not have a sequence, bufr-query gives its dimension size 1,
and it leaves a placeholder dimension (see below) out altogether. The ingestor pads or
restores it to its size N with missing values, so the file still matches the store. A dimension size that does not match
the store raises `DimensionSizeError`.

Dimensions without a `source` get a coordinate of zeros from bufr-query, which the
ingestor drops.

Other details worth knowing:

- Strings are stored as variable length, because their decoded width depends on the
  longest value in each file.
- 64-bit integer variables are stored as floats, so that missing values stay missing.

### Tanks with several mappings

`group_by_variable` can only flatten one sequence per mapping. A tank with several
unrelated sequences has one mapping per sequence, named `bAAA_xxBBB_<profile>.yaml`:

- `b003/xx010` (GNSS-RO) has three profiles on different vertical grids. Each is stored
  as its own dataset: `gnssro_bending_angle`, `gnssro_refractivity`, and
  `gnssro_retrieval`.
- `b001/xx103` (moored buoys) has its records stacked as rows of one dataset. The
  `MetaData/recordType` variable says whether a row is `surface`, `temperature_salinity`,
  `currents`, or `wave_spectra`. Variables that do not apply to a row are missing.

## Tanks that share a dataset

The store refuses an append whose variables differ from what is already stored, because
the variables that were not written would stop growing and rows would no longer line up.

So every tank in a dataset gets the same variables. A variable that a tank does not have
is mapped to a mnemonic no subset contains, `ABSENT`, which reads as all missing. These
are labelled with a comment in the YAML. A variable on a dimension the tank does not have
gets a placeholder dimension on a path no subset contains, such as
`*/ABSENT2{1-14}/ABSENT`, with the same size as in the other tanks.

## Adding or regenerating mappings

Mappings are generated by SPOC's `ush/generate_bufr_tank_yamls.py`. To add a tank:

1. Add it to `configs/bufr/table_a_mapping.yaml`.
2. Produce the generator's inputs for every tank, inside the GEODE container:

    ```bash
    show_queries.x <tank_root>/bAAA/xxBBB > queries/bAAA_xxBBB.txt
    gettab <tank_root>/bAAA/xxBBB > tables/bAAA_xxBBB.txt
    ```

3. Run the generator from the root of a SPOC checkout, such as the `src/spoc` submodule.
   It reads GEODE's `table_a_mapping.yaml`, and SPOC's curated configs supply many
   variable names:

    ```bash
    cd src/spoc
    python ush/generate_bufr_tank_yamls.py queries tables ../../configs/bufr/table_a_mapping.yaml tank/config
    ```

4. Commit the new mappings to SPOC, and update the `src/spoc` submodule here.

The generator reports tanks it could not map, and `problems` it found when giving tanks
in a dataset the same variables. Include every tank in the dataset when you run it, since
adding a tank can change the shared variable list for the others.

Mnemonics starting with `.` are left out, with a comment in the YAML, because
`bufr-query` cannot parse them yet.

## Decoding in parallel

Files larger than `max_batch_bytes` are decoded in batches of messages. Decoding with
`bufr-query` is most of the ingest time (about 60–70% for ABI and VIIRS tanks), and each
batch decodes on its own, so with `decode_workers` above 1 several batches are decoded at
once in worker processes. Only the main process writes, one batch at a time and in file
order, so the store is the same as with one worker.

Each worker uses the memory of one batch, and finished batches wait in the main process
until their turn, so plan on somewhat more than `decode_workers` times the one-worker
peak. With 8 workers and 128 MB batches, one day of ABI clear-sky radiances
(`b021/xx045`, 3.1 GB) took 10 minutes instead of 62 and peaked at 163 GB, and one day of
VIIRS SST (`b012/xx023`, 10.8 GB) took 22 minutes instead of 158 and peaked at 223 GB.
Files at or below `max_batch_bytes` are decoded in the main process as before.

## Known limitations

- **GNSS-RO levels without a location.** About 2% of rows in the `gnssro_bending_angle`
  datasets have no latitude or longitude, and up to 9% for missions with few occultations.
  These levels are in the source BUFR with an impact parameter and frequency but no
  location, bending angle or quality value. They are stored as they are.
- **Chunk sizes.** Variables stored only on `Location` set `chunks: [1000000]`, because
  `bufr-query` otherwise writes each variable as a single netCDF chunk. Tanks grouped by a
  sequence are padded to the longest report, and radar files then exceeded netCDF's 4 GB
  chunk limit (`NetCDF: Bad chunk sizes`). Variables on other dimensions keep the default.
- **HDF5 crash when opening decoded files.** Opening the netCDF file that `bufr-query`
  writes can crash in HDF5 while it reads string fill values. `container_to_xarray` runs
  `gc.collect()` before each open, which prevents it. With the chunked mappings the crash
  happens every time without that call (CrIS direct broadcast and most `b255` tanks), so it
  must not be removed until the cause is found.
- **Restricted tanks** are refused unless `include_restricted` is set. Stored data does not
  yet get restricted file permissions.
- **Open `bufr-query` issues** that affect some tanks:
    - [#171](https://github.com/NOAA-EMC/bufr-query/issues/171): mnemonics starting with
      `.` cannot be queried, so they are left out of the mappings. These include the
      periods of maximum and minimum temperature in some surface tanks.
    - [#172](https://github.com/NOAA-EMC/bufr-query/issues/172): string values that are
      not valid UTF-8 cannot be read from the decoded file, as in `b000/xx101` and
      `b002/xx101`. GEODE repairs them before reading: a character cut off at the end of a
      field is dropped, and other invalid text is read as Latin-1.
    - [#174](https://github.com/NOAA-EMC/bufr-query/issues/174): a query path that names a
      non-replicated sequence crashes. The generated mappings avoid such paths.
    - [#175](https://github.com/NOAA-EMC/bufr-query/issues/175): `datetime` requires a
      minute, so subsets without one use a query that reads as 0.
    - [#176](https://github.com/NOAA-EMC/bufr-query/issues/176): category maps drop
      unlisted values, so GEODE splits datasets itself.
