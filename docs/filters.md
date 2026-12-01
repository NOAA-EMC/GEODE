# Filters

Filters reduce the data that [`geode.get()`](accessing-data.md) returns. Pass
them as a list of single-key dictionaries. The key names the filter and the
value holds its options:

```python
geode.get(
    "atms_npp",
    "2026-09-15T03:00:00",
    "2026-09-15T09:00:00",
    filters=[
        {"variables": ["ObsValue/brightnessTemperature"]},
        {"channels": [1, 2, 3]},
        {"region": "conus"},
        {"thinning": {"grid": 1.0}},
    ],
)
```

## Summary

| Filter                         | Kind     | What it does |
|--------------------------------|----------|--------------|
| [`variables`](#variables)      | select   | Keep only the listed variables. |
| [`channels`](#channels)        | select   | Keep only the listed channels. |
| [`periodic`](#periodic)        | time     | Keep observations in repeating time windows. |
| [`thinning`](#thinning)        | reduce   | Keep one observation per grid cell or distance cluster. |
| [`superobbing`](#superobbing)  | reduce   | Average observations within a grid cell or distance cluster. |
| [`bounding_box`](#bounding_box)| spatial  | Keep observations inside a latitude/longitude box. |
| [`region`](#region)            | spatial  | Keep observations inside a predefined region. |
| [`geojson`](#geojson)          | spatial  | Keep observations inside a GeoJSON geometry. |

## How filters combine

Each dictionary in the list must have exactly one key. Only the first key of
a dictionary is read; any others are ignored. To apply two filters, use two
dictionaries.

GEODE does not apply filters strictly in list order. It runs them in this
sequence:

1. `variables` entries
2. `channels` entries
3. the time window from `start_time` and `end_time`
4. `periodic`, `thinning`, and `superobbing`, in the order you listed them
5. all spatial filters (`bounding_box`, `region`, `geojson`) together

Steps 1–4 are **AND**ed: each one works on what the previous step kept.

The spatial filters in step 5 are **OR**ed: an observation is kept if it falls
inside *any* of them. Two regions give their union, not their intersection.

```python
# Observations in CONUS *or* Hawaii
filters=[{"region": "conus"}, {"region": "hawaii"}]
```

!!! warning "Thinning and superobbing run before spatial filters"
    `thinning` and `superobbing` see every observation in the time window,
    including those outside your spatial filters. Near a spatial boundary
    this changes the result:

    - With `thinning`, a cell that straddles the boundary keeps one
      observation chosen from all its members. If that observation is
      outside the area, the spatial filter drops it, and the cell's
      in-area observations are already gone.
    - With `superobbing`, a straddling cell is averaged over all its
      members, then kept or dropped by where the superob lands.

    The work is also done on the full set, which costs more for a small
    area. Expect some loss of coverage along the edges of the area.

Listing the same filter twice applies it twice. For example, two `thinning`
entries thin the already thinned data.

## Validation

Every filter checks its options when `geode.get` is called, before any data is
read. Invalid options raise
`geode.data.filter.base.ValidationError` with a message of the form
`<FilterClass>: <reason>`. An unknown filter name raises
`ValueError: Unknown filter: <name>`.

---

## `variables`

Keep only the listed variables.

```python
{"variables": ["ObsValue/brightnessTemperature", "MetaData/sensorZenithAngle"]}
```

| Value | Type | Required |
|-------|------|----------|
| variable paths | list of strings | yes |

- Each entry is a `"<group>/<variable>"` path, as shown when you print the
  data tree. A name without a group refers to the root group.
- `MetaData/dateTime`, `MetaData/latitude`, `MetaData/longitude`, and the
  `Location` dimension are always kept, so the time window and spatial filters
  still work. The `Channel` coordinate is kept when present.
- Groups with no listed variables are dropped. Root attributes are kept.
- The list must be non-empty, contain only strings, and have no duplicates.

## `channels`

Keep only the listed channels of a multi-channel instrument.

```python
{"channels": [1, 2, 3, 15]}
```

| Value | Type | Required |
|-------|------|----------|
| channel numbers | list of integers | yes |

- Values are matched against the values of the `Channel` coordinate, not
  array positions. For an instrument whose channels are numbered from 1,
  `[1, 2]` selects the first two channels.
- Channel numbers that are not in the data are ignored.
- Variables without a `Channel` dimension are unchanged.
- If the data has no `Channel` coordinate, a warning is issued and the filter
  does nothing.
- The list must be non-empty, contain only positive integers, and have no
  duplicates.

## `periodic`

Keep observations that fall in a short window repeated at a fixed period, for
example the first hour of every three hours.

```python
{"periodic": {"period": 6, "window": "00:30"}}
```

| Key      | Type                        | Required | Description |
|----------|-----------------------------|----------|-------------|
| `period` | duration (see below)        | yes      | Time between the starts of consecutive windows. |
| `window` | duration (see below)        | yes      | Length of each window. |

A duration may be:

| Form | Example | Meaning |
|------|---------|---------|
| integer | `3` | hours |
| float | `1.5` | hours (1 h 30 min) |
| string `"H"` | `"3"` | hours |
| string `"H:M"` | `"0:30"` | hours and minutes |
| string `"H:M:S"` | `"0:00:45"` | hours, minutes, and seconds |
| `numpy.timedelta64` | `np.timedelta64(90, "m")` | as given |

Rules:

- Both values must be positive, and `period` must be greater than or equal to
  `window`.
- Windows start at the **first observation in stored order** after time-window
  selection, not at `start_time`. Windows are `[t, t + window]` for
  `t = first, first + period, first + 2·period, …`, including both ends.
  This filter assumes timestamps are sorted: it generates window starts only
  up to the last stored timestamp, so unsorted input can omit observations
  or return no data.

```python
# Observations within 30 minutes after each 6-hour step,
# starting from the first observation in the window
{"periodic": {"period": 6, "window": "0:30"}}
```

## `thinning`

Reduce data density by keeping **one observation** from each grid cell or
distance cluster. Values are not changed.

```python
{"thinning": {"grid": [1.0, 1.25], "strategy": "center"}}
{"thinning": {"distance": 100, "units": "km", "strategy": "random", "seed": 7}}
```

| Key        | Type                          | Required          | Default    | Description |
|------------|-------------------------------|-------------------|------------|-------------|
| `grid`     | number or `[dlat, dlon]`      | one of `grid` / `distance` | — | Grid cell size in degrees. A single number uses the same size for latitude and longitude. |
| `distance` | number                        | one of `grid` / `distance` | — | Cluster size. |
| `units`    | `"km"` or `"deg"`             | no                | `"km"`     | Units of `distance`. One degree is taken as 111.195 km. Ignored with `grid`. |
| `strategy` | `"center"`, `"first"`, `"random"` | no            | `"center"` | Which observation to keep in each cell or cluster. |
| `seed`     | integer                       | no                | `42`       | Random seed for `strategy: "random"`. |

Give exactly one of `grid` or `distance`. Every size must be a finite
positive number.

**Grid mode** bins observations on a reduced (approximately equal-area)
latitude/longitude grid. Latitude bands are `dlat` degrees tall. Each band is
divided into `round(360·cos(lat) / dlon)` cells (at least one), so cells keep
about the same width in kilometres toward the poles.

**Distance mode** groups observations so that every member of a group is
within about `distance` of the group's first member. The groups are built
from 3D Cartesian coordinates, so they work across the poles and the
antimeridian.

**Strategies:**

| Strategy | Keeps |
|----------|-------|
| `center` | The observation nearest the grid cell centre (grid mode) or the group's centroid (distance mode). |
| `first`  | The first observation in the cell or group, in stored order. With time-sorted data this is the earliest. |
| `random` | A random observation, reproducible for a given `seed`. |

Observations with missing latitude or longitude are dropped. The kept
observations stay in their original order.

## `superobbing`

Reduce data density by **combining** all observations in each grid cell or
distance cluster into one superobservation.

```python
{"superobbing": {"grid": 0.5, "aggregation": "mean", "min_obs": 3}}
{"superobbing": {"distance": 0.25, "units": "deg", "aggregation": "median"}}
```

| Key           | Type                          | Required          | Default  | Description |
|---------------|-------------------------------|-------------------|----------|-------------|
| `grid`        | number or `[dlat, dlon]`      | one of `grid` / `distance` | — | Grid cell size in degrees. Same grid as [`thinning`](#thinning). |
| `distance`    | number                        | one of `grid` / `distance` | — | Cluster size. Same clustering as `thinning`. |
| `units`       | `"km"` or `"deg"`             | no                | `"km"`   | Units of `distance`. |
| `aggregation` | `"mean"`, `"median"`, `"first"` | no              | `"mean"` | How to combine values in a cell. |
| `min_obs`     | integer ≥ 1                   | no                | `1`      | Drop cells with fewer observations than this. |

How each variable is combined:

| Variable | Result |
|----------|--------|
| Floating-point values | `mean` or `median` of the members, ignoring `NaN`. `NaN` if every member is `NaN`. |
| `MetaData/longitude` as a data variable | Circular mean or median, so cells across the antimeridian average correctly. Returned in the same convention as the input (−180–180 or 0–360). |
| `MetaData/dateTime` as a data variable | Mean or median time. |
| Integer, string, and other non-float values | Value of the first member. |
| Coordinates along `Location`, including `dateTime`, `latitude`, and `longitude` in NCEP observation-builder output | Value of the first member, rather than a mean or median. |
| Variables without a `Location` dimension | Unchanged. |
| Any variable with `aggregation: "first"` | Value of the first member. |

Multi-channel variables are combined channel by channel.

Superobs are returned in order of each cell's first member. If the input was
time-sorted, the output is re-sorted by `MetaData/dateTime` so that
`is_sorted` stays true.

Only the members of kept cells are read from storage.

## `bounding_box`

Keep observations inside a latitude/longitude rectangle.

```python
{"bounding_box": {"min_lat": 20, "max_lat": 55, "min_lon": -130, "max_lon": -60}}
```

| Key       | Type   | Required |
|-----------|--------|----------|
| `min_lat` | number | yes |
| `max_lat` | number | yes |
| `min_lon` | number | yes |
| `max_lon` | number | yes |

- Bounds are inclusive.
- `min_lat` must not be greater than `max_lat`, and `min_lon` must not be
  greater than `max_lon`.
- Longitudes are compared directly with the stored values, so use the same
  convention as the data (−180–180 or 0–360).
- A box cannot cross the antimeridian. To cover one, use two boxes; spatial
  filters are ORed:

    ```python
    filters=[
        {"bounding_box": {"min_lat": -10, "max_lat": 10, "min_lon": 170, "max_lon": 180}},
        {"bounding_box": {"min_lat": -10, "max_lat": 10, "min_lon": -180, "max_lon": -170}},
    ]
    ```

## `region`

Keep observations inside a predefined region shipped with GEODE.

```python
{"region": "conus"}
{"region": {"name": "hawaii", "border_width": 2.0}}
```

| Form | Description |
|------|-------------|
| string | Region name. |
| mapping with `name` | Region name, plus options below. |

| Key            | Type   | Required | Description |
|----------------|--------|----------|-------------|
| `name`         | string | yes      | Region name (case-insensitive). |
| `border_width` | number | no       | Grow the region outward by this many **degrees** on every side. Parts pushed past ±180° longitude wrap to the other side. |

Points on a region's boundary are included. Region shapes use longitudes from
−180 to 180, so data stored with 0–360 longitudes will not match regions west
of the prime meridian.

### Available regions

| Name                     | Latitude      | Longitude              | Notes |
|--------------------------|---------------|------------------------|-------|
| `global`                 | 90°S – 90°N   | 180°W – 180°E          | |
| `northern_hemisphere`    | 0° – 90°N     | all                    | |
| `southern_hemisphere`    | 90°S – 0°     | all                    | |
| `tropics`                | 20°S – 20°N   | all                    | |
| `nh_extratropics`        | 20°N – 80°N   | all                    | |
| `sh_extratropics`        | 80°S – 20°S   | all                    | |
| `north_polar`            | 60°N – 90°N   | all                    | |
| `south_polar`            | 90°S – 60°S   | all                    | |
| `pna`                    | 20°N – 75°N   | 180°W – 40°W           | Pacific–North America |
| `conus`                  | 24.5°N – 49.4°N | 124.7°W – 66.9°W     | Outline of the contiguous US |
| `alaska`                 | 51°N – 71.5°N | crosses 180°           | Includes the Aleutians |
| `hawaii`                 | 18.5°N – 22.5°N | 160.8°W – 154.4°W    | |
| `puerto_rico`            | 17.8°N – 18.6°N | 68°W – 65.2°W        | |
| `guam`                   | 13.2°N – 15.4°N | 144.5°E – 146°E      | |
| `atlantic_basin`         | 0° – 60°N     | 104°W – 0°             | Tropical cyclone basin |
| `eastern_pacific_basin`  | 0° – 40°N     | 140°W – 77.5°W         | Tropical cyclone basin |
| `central_pacific_basin`  | 0° – 40°N     | 180° – 140°W           | Tropical cyclone basin |
| `nino12`                 | 10°S – 0°     | 90°W – 80°W            | Niño 1+2 |
| `nino3`                  | 5°S – 5°N     | 150°W – 90°W           | Niño 3 |
| `nino34`                 | 5°S – 5°N     | 170°W – 120°W          | Niño 3.4 |
| `nino4`                  | 5°S – 5°N     | 160°E – 150°W          | Niño 4, crosses 180° |

The extents above are bounding boxes. `conus`, `alaska`, and the basins are
polygons. The region files are in `src/geode/data/filter/regions/`, and the
list of names is available from Python:

```python
from geode.data.filter.region import region_catalog
print(region_catalog.names)
```

## `geojson`

Keep observations inside any GeoJSON geometry, given inline or as a file.

```python
# Inline geometry
{"geojson": {
    "type": "Polygon",
    "coordinates": [[[-100, 30], [-90, 30], [-90, 40], [-100, 40], [-100, 30]]],
}}

# From a file
{"geojson": "~/shapes/my_domain.geojson"}
```

| Form | Description |
|------|-------------|
| mapping | A GeoJSON **geometry** object (`Polygon`, `MultiPolygon`, …) with a `type` key. |
| string | Path to a file holding a GeoJSON geometry. `~` is expanded and relative paths are resolved from the current directory. The file must exist. |

- Coordinates are `[longitude, latitude]`, as GeoJSON requires.
- Points on the boundary are included.
- Pass a geometry, not a `Feature` or `FeatureCollection`. To use a feature,
  pass its `"geometry"` member.
- The geometry is used as given, with no antimeridian handling. Split shapes
  that cross 180° into a `MultiPolygon`, as the bundled `alaska` and `nino4`
  regions do.

---

## Examples

**Clear-sky radiance subset over the Atlantic basin, thinned to about 100 km:**

```python
geode.get(
    "atms_npp", "2026-09-15T03:00:00", "2026-09-15T09:00:00",
    filters=[
        {"variables": ["ObsValue/brightnessTemperature"]},
        {"channels": [5, 6, 7, 8, 9]},
        {"thinning": {"distance": 100, "strategy": "center"}},
        {"region": "atlantic_basin"},
    ],
)
```

**Hourly snapshots of surface observations in CONUS, averaged on a 0.5° grid:**

```python
geode.get(
    "synop", "2026-09-15", "2026-09-16",
    filters=[
        {"periodic": {"period": 1, "window": "0:10"}},
        {"superobbing": {"grid": 0.5, "aggregation": "median", "min_obs": 2}},
        {"region": "conus"},
    ],
)
```
