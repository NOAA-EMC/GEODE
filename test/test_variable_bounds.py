"""Tests for VariableBoundsFilter covering all review fixes and edge cases."""

import datetime
import importlib
import inspect

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from geode.data.filter.base import AndFilter, FilterBase, ValidationError
from geode.data.filter.factory import make_filter
from geode.data.filter.variable_bounds import (
    VariableBoundsFilter,
    _evaluate_condition,
)
from geode.data.keys import (
    LatitudeKey,
    LocationKey,
    LongitudeKey,
    SortedTimeKey,
    TimeIndexKey,
    TimeKey,
)

apply_mod = importlib.import_module("geode.data.filter.apply")


def _make_dt(
    groups: dict[str, dict[str, tuple[tuple[str, ...] | str, np.ndarray]]],
    *,
    location_coord: np.ndarray | None = None,
) -> xr.DataTree:
    """Build a DataTree from {group: {var: (dims, data)}} with optional root Location."""
    nodes: dict[str, xr.Dataset] = {}
    if location_coord is not None:
        nodes["/"] = xr.Dataset(coords={LocationKey: location_coord})
    for group, variables in groups.items():
        nodes[f"/{group}"] = xr.Dataset(variables)
    return xr.DataTree.from_dict(nodes)


# ---------------------------------------------------------------------------
# Registration, inheritance, and signature contracts
# ---------------------------------------------------------------------------


class TestContract:
    def test_factory_registers_variable_bounds(self):
        flt = make_filter(
            "variable_bounds",
            {"variable": "ObsValue/airTemperature", "gt": 270.0},
        )
        assert isinstance(flt, VariableBoundsFilter)
        assert isinstance(flt, AndFilter)

    def test_validation_error_and_init_inherited_from_base(self):
        assert "_validation_error" not in VariableBoundsFilter.__dict__
        assert "__init__" not in VariableBoundsFilter.__dict__
        assert (
            VariableBoundsFilter._validation_error.__func__
            is FilterBase._validation_error.__func__
        )

    def test_apply_parameter_matches_base_signature(self):
        params = list(inspect.signature(VariableBoundsFilter.apply).parameters)
        base_params = list(inspect.signature(AndFilter.apply).parameters)
        assert params == base_params == ["self", "dt"]

    def test_validation_error_reports_class_name(self):
        with pytest.raises(ValidationError) as exc_info:
            VariableBoundsFilter("not-a-dict")
        assert exc_info.value.filter_type == "VariableBoundsFilter"


# ---------------------------------------------------------------------------
# Validation rules (Rounds 1, 2, 3, and 4)
# ---------------------------------------------------------------------------


class TestValidation:
    @pytest.mark.parametrize("bad_arg", ["conditions", 123, None, ["a"], ("a",)])
    def test_rejects_non_dict_argument(self, bad_arg):
        with pytest.raises(ValidationError, match="must be a dict"):
            VariableBoundsFilter(bad_arg)

    def test_rejects_mixing_conditions_with_top_level_keys(self):
        with pytest.raises(ValidationError, match="Do not mix 'conditions'"):
            VariableBoundsFilter(
                {
                    "conditions": [{"variable": "ObsValue/t", "gt": 0}],
                    "variable": "ObsValue/t",
                }
            )

    @pytest.mark.parametrize("bad_conditions", [[], (), "abc", {"variable": "x"}])
    def test_rejects_empty_or_non_sequence_conditions(self, bad_conditions):
        with pytest.raises(ValidationError, match="non-empty list"):
            VariableBoundsFilter({"conditions": bad_conditions})

    def test_rejects_unknown_keys_and_missing_operator_or_variable(self):
        with pytest.raises(ValidationError, match="Unknown keys"):
            VariableBoundsFilter({"variable": "ObsValue/t", "gt": 0, "bogus": 1})
        with pytest.raises(ValidationError, match="non-empty string 'variable'"):
            VariableBoundsFilter({"variable": "   ", "gt": 0})
        with pytest.raises(ValidationError, match="at least one operator"):
            VariableBoundsFilter({"variable": "ObsValue/t"})

    @pytest.mark.parametrize(
        "op", ["min", "max", "eq", "ne", "gt", "ge", "lt", "le"]
    )
    @pytest.mark.parametrize(
        "bad_val", [[250, 300], (250, 300), {"a": 1}, np.array([1, 2]), None]
    )
    def test_rejects_non_scalar_single_operands(self, op, bad_val):
        with pytest.raises(ValidationError, match="requires a scalar value"):
            VariableBoundsFilter({"variable": "ObsValue/t", op: bad_val})

    @pytest.mark.parametrize(
        "bad_between",
        [
            [250],
            [250, 260, 270],
            "12",
            {1, 2},
            [[250], [300]],
            [250, (300,)],
            [None, 300],
        ],
    )
    def test_rejects_invalid_or_non_scalar_between(self, bad_between):
        with pytest.raises(ValidationError):
            VariableBoundsFilter({"variable": "ObsValue/t", "between": bad_between})

    @pytest.mark.parametrize("set_op", ["is_in", "not_in"])
    @pytest.mark.parametrize(
        "bad_vals",
        [
            [],
            (),
            set(),
            "abc",
            {"a": 1},
            [[1]],
            [1, (2, 3)],
            {(1, 2)},
            [1, None],
        ],
    )
    def test_rejects_invalid_or_non_scalar_set_elements(self, set_op, bad_vals):
        with pytest.raises(ValidationError):
            VariableBoundsFilter({"variable": "ObsValue/t", set_op: bad_vals})

    @pytest.mark.parametrize(
        "missing_val",
        [
            float("nan"),
            np.nan,
            complex(float("nan"), 0.0),
            complex(0.0, float("nan")),
            np.datetime64("NaT", "ns"),
            np.timedelta64("NaT", "s"),
            pd.NaT,
        ],
    )
    def test_rejects_nan_and_nat_operands(self, missing_val):
        with pytest.raises(ValidationError, match="must not be NaN or NaT"):
            VariableBoundsFilter({"variable": "ObsValue/t", "min": missing_val})
        with pytest.raises(ValidationError, match="must not be NaN or NaT"):
            VariableBoundsFilter(
                {"variable": "ObsValue/t", "between": [missing_val, 1]}
            )
        with pytest.raises(ValidationError, match="must not contain NaN or NaT"):
            VariableBoundsFilter({"variable": "ObsValue/t", "is_in": [1, missing_val]})
        with pytest.raises(ValidationError, match="must not contain NaN or NaT"):
            VariableBoundsFilter(
                {"variable": "ObsValue/t", "not_in": [1, missing_val]}
            )

    @pytest.mark.parametrize("bad_inclusive", [[], {}, 123, None, True, "open"])
    def test_rejects_unhashable_and_invalid_inclusive_as_validation_error(
        self, bad_inclusive
    ):
        with pytest.raises(ValidationError, match="invalid 'inclusive' value"):
            VariableBoundsFilter(
                {
                    "variable": "ObsValue/t",
                    "between": [0, 10],
                    "inclusive": bad_inclusive,
                }
            )

    @pytest.mark.parametrize(
        "op_kwargs",
        [
            {"eq": 5},
            {"ne": 5},
            {"gt": 5},
            {"ge": 5},
            {"lt": 5},
            {"le": 5},
            {"is_in": [5]},
            {"not_in": [5]},
        ],
    )
    def test_rejects_inclusive_without_bound_operators(self, op_kwargs):
        with pytest.raises(
            ValidationError, match="only valid with 'min', 'max', or 'between'"
        ):
            VariableBoundsFilter(
                {"variable": "ObsValue/t", "inclusive": "both", **op_kwargs}
            )

    @pytest.mark.parametrize("side_op", ["min", "max"])
    @pytest.mark.parametrize("inc", ["left", "right"])
    def test_rejects_left_right_inclusive_for_single_bound(self, side_op, inc):
        with pytest.raises(
            ValidationError,
            match="only valid with 'between' or both 'min' and 'max'",
        ):
            VariableBoundsFilter(
                {"variable": "ObsValue/t", side_op: 5, "inclusive": inc}
            )

    def test_rejects_reversed_and_uncomparable_bounds(self):
        with pytest.raises(ValidationError, match="exceeds 'max'"):
            VariableBoundsFilter({"variable": "ObsValue/t", "min": 10, "max": 5})
        with pytest.raises(ValidationError, match="must be comparable"):
            VariableBoundsFilter({"variable": "ObsValue/t", "min": "a", "max": 5})
        with pytest.raises(ValidationError, match="lower bound .* exceeds upper bound"):
            VariableBoundsFilter({"variable": "ObsValue/t", "between": [10, 5]})
        with pytest.raises(ValidationError, match="must be comparable"):
            VariableBoundsFilter(
                {
                    "variable": "ObsValue/t",
                    "between": [
                        datetime.date(2025, 1, 1),
                        datetime.datetime(2025, 1, 2),
                    ],
                }
            )

    def test_mixed_bytes_and_str_bounds_use_decoded_comparison(self):
        dt = _make_dt(
            {"MetaData": {"name": ((LocationKey,), np.array(["a", "b", "c"]))}}
        )
        res_mm = VariableBoundsFilter(
            {"variable": "MetaData/name", "min": b"a", "max": "b"}
        ).apply(dt)
        assert res_mm["MetaData/name"].values.tolist() == ["a", "b"]

        res_bt = VariableBoundsFilter(
            {"variable": "MetaData/name", "between": [b"a", "b"]}
        ).apply(dt)
        assert res_bt["MetaData/name"].values.tolist() == ["a", "b"]

        with pytest.raises(ValidationError, match="exceeds 'max'"):
            VariableBoundsFilter(
                {"variable": "MetaData/name", "min": b"z", "max": "b"}
            )
        with pytest.raises(ValidationError, match="lower bound .* exceeds upper bound"):
            VariableBoundsFilter(
                {"variable": "MetaData/name", "between": [b"z", "b"]}
            )

    @pytest.mark.parametrize(
        "bad_channel", [True, False, np.bool_(True), 1.5, "0", None]
    )
    def test_rejects_non_int_or_bool_channel(self, bad_channel):
        with pytest.raises(ValidationError, match="'channel' must be an integer"):
            VariableBoundsFilter(
                {"variable": "ObsValue/bt", "channel": bad_channel, "gt": 200.0}
            )


# ---------------------------------------------------------------------------
# Inclusive semantics
# ---------------------------------------------------------------------------


class TestInclusiveSemantics:
    @pytest.mark.parametrize(
        ("inclusive", "expected"),
        [
            ("both", [1.0, 2.0, 3.0]),
            ("left", [1.0, 2.0]),
            ("right", [2.0, 3.0]),
            ("neither", [2.0]),
        ],
    )
    def test_between_and_min_max_inclusive_modes(self, inclusive, expected):
        dt = _make_dt(
            {"ObsValue": {"x": ((LocationKey,), np.array([0.0, 1.0, 2.0, 3.0, 4.0]))}}
        )
        res_between = VariableBoundsFilter(
            {"variable": "ObsValue/x", "between": [1.0, 3.0], "inclusive": inclusive}
        ).apply(dt)
        res_minmax = VariableBoundsFilter(
            {
                "variable": "ObsValue/x",
                "min": 1.0,
                "max": 3.0,
                "inclusive": inclusive,
            }
        ).apply(dt)
        np.testing.assert_array_equal(res_between["ObsValue/x"].values, expected)
        np.testing.assert_array_equal(res_minmax["ObsValue/x"].values, expected)

    def test_single_bound_allows_both_and_neither(self):
        dt = _make_dt(
            {"ObsValue": {"x": ((LocationKey,), np.array([1.0, 2.0, 3.0]))}}
        )
        np.testing.assert_array_equal(
            VariableBoundsFilter(
                {"variable": "ObsValue/x", "min": 2.0, "inclusive": "both"}
            )
            .apply(dt)["ObsValue/x"]
            .values,
            [2.0, 3.0],
        )
        np.testing.assert_array_equal(
            VariableBoundsFilter(
                {"variable": "ObsValue/x", "min": 2.0, "inclusive": "neither"}
            )
            .apply(dt)["ObsValue/x"]
            .values,
            [3.0],
        )
        np.testing.assert_array_equal(
            VariableBoundsFilter(
                {"variable": "ObsValue/x", "max": 2.0, "inclusive": "neither"}
            )
            .apply(dt)["ObsValue/x"]
            .values,
            [1.0],
        )

    def test_mixed_bound_and_non_bound_operator_with_inclusive(self):
        dt = _make_dt(
            {"ObsValue": {"x": ((LocationKey,), np.array([1.0, 2.0, 3.0, 4.0, 5.0]))}}
        )
        result = VariableBoundsFilter(
            {
                "variable": "ObsValue/x",
                "min": 1.0,
                "max": 5.0,
                "ne": 3.0,
                "inclusive": "neither",
            }
        ).apply(dt)
        np.testing.assert_array_equal(result["ObsValue/x"].values, [2.0, 4.0])


# ---------------------------------------------------------------------------
# Exact Location alignment
# ---------------------------------------------------------------------------


class TestAlignment:
    def test_raises_on_missing_or_extra_location_labels(self):
        dt = xr.DataTree.from_dict(
            {
                "/ObsValue": xr.Dataset(
                    {"a": ((LocationKey,), np.array([1.0, 2.0, 3.0]))},
                    coords={LocationKey: [0, 1, 2]},
                ),
                "/MetaData": xr.Dataset(
                    {"b": ((LocationKey,), np.array([10.0, 20.0]))},
                    coords={LocationKey: [0, 1]},
                ),
            }
        )
        flt = VariableBoundsFilter(
            {
                "conditions": [
                    {"variable": "ObsValue/a", "gt": 0.0},
                    {"variable": "MetaData/b", "gt": 0.0},
                ]
            }
        )
        with pytest.raises(ValueError):
            flt.apply(dt)

    def test_raises_on_reordered_location_labels_same_length(self):
        dt = xr.DataTree.from_dict(
            {
                "/ObsValue": xr.Dataset(
                    {"a": ((LocationKey,), np.array([1.0, 2.0, 3.0]))},
                    coords={LocationKey: [0, 1, 2]},
                ),
                "/MetaData": xr.Dataset(
                    {"b": ((LocationKey,), np.array([30.0, 20.0, 10.0]))},
                    coords={LocationKey: [2, 1, 0]},
                ),
            }
        )
        flt = VariableBoundsFilter(
            {
                "conditions": [
                    {"variable": "ObsValue/a", "ge": 2.0},
                    {"variable": "MetaData/b", "ge": 20.0},
                ]
            }
        )
        with pytest.raises(ValueError):
            flt.apply(dt)


# ---------------------------------------------------------------------------
# NaN / NaT / None handling and object-dtype range operators
# ---------------------------------------------------------------------------


class TestMissingValuesAndObjectDtype:
    def test_ne_and_not_in_exclude_nan_complex_nan_nat_and_none(self):
        t0 = np.datetime64("2025-01-01T00:00:00")
        t1 = np.datetime64("2025-01-02T00:00:00")
        d0 = np.timedelta64(1, "s")
        d1 = np.timedelta64(2, "s")

        dt = _make_dt(
            {
                "ObsValue": {
                    "flt": ((LocationKey,), np.array([1.0, np.nan, 2.0])),
                    "cplx": ((LocationKey,), np.array([1 + 0j, np.nan + 0j, 2 + 0j])),
                    "ts": (
                        (LocationKey,),
                        np.array([t0, np.datetime64("NaT", "s"), t1]),
                    ),
                    "td": (
                        (LocationKey,),
                        np.array([d0, np.timedelta64("NaT", "s"), d1]),
                    ),
                    "obj": (
                        (LocationKey,),
                        np.array(["a", None, "b"], dtype=object),
                    ),
                }
            }
        )

        cases = [
            ("ObsValue/flt", 1.0),
            ("ObsValue/cplx", 1 + 0j),
            ("ObsValue/ts", t0),
            ("ObsValue/td", d0),
            ("ObsValue/obj", "a"),
        ]
        for var, excluded in cases:
            ne_res = VariableBoundsFilter({"variable": var, "ne": excluded}).apply(dt)
            nin_res = VariableBoundsFilter(
                {"variable": var, "not_in": [excluded]}
            ).apply(dt)
            assert ne_res[var].sizes[LocationKey] == 1
            assert nin_res[var].sizes[LocationKey] == 1
            assert ne_res[var].values[0] != excluded

    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [
            ({"min": "b"}, ["b", "c"]),
            ({"min": "b", "inclusive": "neither"}, ["c"]),
            ({"max": "b"}, ["a", "b"]),
            ({"gt": "a"}, ["b", "c"]),
            ({"ge": "b"}, ["b", "c"]),
            ({"lt": "c"}, ["a", "b"]),
            ({"le": "b"}, ["a", "b"]),
            ({"between": ["a", "b"]}, ["a", "b"]),
            ({"between": ["a", "c"], "inclusive": "neither"}, ["b"]),
            ({"eq": "b"}, ["b"]),
            ({"is_in": ["a", "c"]}, ["a", "c"]),
        ],
    )
    def test_object_dtype_range_and_equality_ops_with_none_and_nan(
        self, kwargs, expected
    ):
        arr = np.array(["a", None, "b", np.nan, "c"], dtype=object)
        dt = _make_dt({"MetaData": {"station": ((LocationKey,), arr)}})
        result = VariableBoundsFilter(
            {"variable": "MetaData/station", **kwargs}
        ).apply(dt)
        assert result["MetaData/station"].values.tolist() == expected

    def test_all_none_object_array_returns_empty_without_error(self):
        arr = np.array([None, None], dtype=object)
        dt = _make_dt({"MetaData": {"station": ((LocationKey,), arr)}})
        result = VariableBoundsFilter(
            {"variable": "MetaData/station", "between": ["a", "z"]}
        ).apply(dt)
        assert result["MetaData/station"].sizes[LocationKey] == 0


# ---------------------------------------------------------------------------
# Lossless UTF-8 surrogateescape bytes decoding
# ---------------------------------------------------------------------------


class TestBytesDecoding:
    def test_fixed_width_bytes_and_object_bytes_use_surrogateescape(self):
        s_arr = np.array(
            [b"caf\xc3\xa9", b"bad\xff", b"bad\xfe", b"bad\xef\xbf\xbd", b"ok\x00\x00"],
            dtype="S12",
        )
        o_arr = np.array(
            [
                b"caf\xc3\xa9",
                b"bad\xff",
                b"bad\xfe",
                b"bad\xef\xbf\xbd",
                b"ok\x00\x00",
                None,
            ],
            dtype=object,
        )
        dt_s = _make_dt({"MetaData": {"name": ((LocationKey,), s_arr)}})
        dt_o = _make_dt({"MetaData": {"name": ((LocationKey,), o_arr)}})

        for dt, expected_ok in ((dt_s, b"ok"), (dt_o, b"ok\x00\x00")):
            res_utf8 = VariableBoundsFilter(
                {"variable": "MetaData/name", "eq": "café"}
            ).apply(dt)
            assert res_utf8["MetaData/name"].values.tolist() == [b"caf\xc3\xa9"]

            res_ff = VariableBoundsFilter(
                {"variable": "MetaData/name", "eq": b"bad\xff"}
            ).apply(dt)
            assert res_ff["MetaData/name"].values.tolist() == [b"bad\xff"]

            res_ne_ff = VariableBoundsFilter(
                {"variable": "MetaData/name", "ne": b"bad\xff"}
            ).apply(dt)
            assert res_ne_ff["MetaData/name"].values.tolist() == [
                b"caf\xc3\xa9",
                b"bad\xfe",
                b"bad\xef\xbf\xbd",
                expected_ok,
            ]

            res_fe = VariableBoundsFilter(
                {"variable": "MetaData/name", "is_in": [b"bad\xfe"]}
            ).apply(dt)
            assert res_fe["MetaData/name"].values.tolist() == [b"bad\xfe"]

            res_fffd = VariableBoundsFilter(
                {"variable": "MetaData/name", "eq": "bad\ufffd"}
            ).apply(dt)
            assert res_fffd["MetaData/name"].values.tolist() == [b"bad\xef\xbf\xbd"]

            res_nul = VariableBoundsFilter(
                {"variable": "MetaData/name", "is_in": [b"ok\x00\x00"]}
            ).apply(dt)
            assert res_nul["MetaData/name"].values.tolist() == [expected_ok]

    def test_bytes_operand_matches_unicode_array(self):
        dt = _make_dt(
            {"MetaData": {"name": ((LocationKey,), np.array(["café", "bad\ufffd"]))}}
        )
        result = VariableBoundsFilter(
            {"variable": "MetaData/name", "eq": b"caf\xc3\xa9"}
        ).apply(dt)
        assert result["MetaData/name"].values.tolist() == ["café"]

        no_collision = VariableBoundsFilter(
            {"variable": "MetaData/name", "eq": b"bad\xff"}
        ).apply(dt)
        assert no_collision["MetaData/name"].sizes[LocationKey] == 0


# ---------------------------------------------------------------------------
# String / Python / pandas datetime and timedelta operands
# ---------------------------------------------------------------------------


class TestTemporalOperands:
    def test_datetime_date_and_tz_aware_timestamps(self):
        times = np.array(
            [
                "2025-01-02T16:00:00",
                "2025-01-02T17:00:00",
                "2025-01-02T18:00:00",
            ],
            dtype="datetime64[ns]",
        )
        dt = _make_dt({"MetaData": {"time": ((LocationKey,), times)}})

        tz_minus5 = datetime.timezone(datetime.timedelta(hours=-5))
        res_dt = VariableBoundsFilter(
            {
                "variable": "MetaData/time",
                "eq": datetime.datetime(2025, 1, 2, 12, 0, tzinfo=tz_minus5),
            }
        ).apply(dt)
        np.testing.assert_array_equal(res_dt["MetaData/time"].values, times[1:2])

        res_pd = VariableBoundsFilter(
            {
                "variable": "MetaData/time",
                "is_in": [pd.Timestamp("2025-01-02T12:00:00-05:00")],
            }
        ).apply(dt)
        np.testing.assert_array_equal(res_pd["MetaData/time"].values, times[1:2])

        res_date = VariableBoundsFilter(
            {"variable": "MetaData/time", "ge": datetime.date(2025, 1, 2)}
        ).apply(dt)
        assert res_date is dt

    def test_iso_string_operands_and_tz_conversion(self):
        times = np.array(
            [
                "2025-01-02T16:00:00",
                "2025-01-02T17:00:00",
                "2025-01-02T18:00:00",
            ],
            dtype="datetime64[ns]",
        )
        dt = _make_dt({"MetaData": {"time": ((LocationKey,), times)}})

        res_z = VariableBoundsFilter(
            {"variable": "MetaData/time", "eq": "2025-01-02T17:00:00Z"}
        ).apply(dt)
        np.testing.assert_array_equal(res_z["MetaData/time"].values, times[1:2])

        res_offset = VariableBoundsFilter(
            {"variable": "MetaData/time", "eq": "2025-01-02T12:00:00-05:00"}
        ).apply(dt)
        np.testing.assert_array_equal(res_offset["MetaData/time"].values, times[1:2])

        res_in = VariableBoundsFilter(
            {
                "variable": "MetaData/time",
                "is_in": ["2025-01-02T16:00:00Z", "2025-01-02T18:00:00Z"],
            }
        ).apply(dt)
        np.testing.assert_array_equal(res_in["MetaData/time"].values, times[[0, 2]])

    def test_iso_string_between_bounds(self):
        times = np.array(
            [
                "2025-01-02T16:00:00",
                "2025-01-02T17:00:00",
                "2025-01-02T18:00:00",
            ],
            dtype="datetime64[ns]",
        )
        dt = _make_dt({"MetaData": {"time": ((LocationKey,), times)}})
        res = VariableBoundsFilter(
            {
                "variable": "MetaData/time",
                "between": ["2025-01-02T16:30:00Z", "2025-01-02T17:30:00Z"],
            }
        ).apply(dt)
        np.testing.assert_array_equal(res["MetaData/time"].values, times[1:2])

    @pytest.mark.parametrize("bad_str", ["NaT", "", "not-a-timestamp"])
    def test_invalid_or_nat_string_temporal_operand_raises_value_error(self, bad_str):
        times = np.array(["2025-01-02T16:00:00"], dtype="datetime64[ns]")
        dt = _make_dt({"MetaData": {"time": ((LocationKey,), times)}})
        with pytest.raises(ValueError, match=r"MetaData/time"):
            VariableBoundsFilter({"variable": "MetaData/time", "eq": bad_str}).apply(dt)

    def test_naive_datetime_and_string_treated_as_utc(self):
        times = np.array(
            ["2025-01-02T12:00:00", "2025-01-02T17:00:00"],
            dtype="datetime64[ns]",
        )
        dt = _make_dt({"MetaData": {"time": ((LocationKey,), times)}})

        for operand in (
            datetime.datetime(2025, 1, 2, 12, 0),
            pd.Timestamp("2025-01-02 12:00:00"),
            "2025-01-02T12:00:00",
        ):
            res = VariableBoundsFilter(
                {"variable": "MetaData/time", "eq": operand}
            ).apply(dt)
            np.testing.assert_array_equal(res["MetaData/time"].values, times[0:1])

    @pytest.mark.parametrize(
        "out_of_range",
        [
            datetime.date(9999, 12, 31),
            datetime.datetime(9999, 12, 31, 23, 59, 59),
            datetime.date(1, 1, 1),
            np.datetime64("9999-12-31"),
            "9999-12-31T00:00:00Z",
        ],
    )
    def test_out_of_range_temporal_operand_rejected_for_ns_array(self, out_of_range):
        times = np.array(["2025-01-02T12:00:00"], dtype="datetime64[ns]")
        dt = _make_dt({"MetaData": {"time": ((LocationKey,), times)}})
        with pytest.raises(ValueError, match=r"MetaData/time.*datetime64\[ns\]"):
            VariableBoundsFilter(
                {"variable": "MetaData/time", "max": out_of_range}
            ).apply(dt)

    def test_far_future_date_allowed_for_coarser_dtype(self):
        days = np.array(["2025-01-01", "2025-01-02"], dtype="datetime64[D]")
        dt = _make_dt({"MetaData": {"day": ((LocationKey,), days)}})
        res = VariableBoundsFilter(
            {"variable": "MetaData/day", "max": datetime.date(9999, 12, 31)}
        ).apply(dt)
        assert res is dt

    def test_datetime_operand_not_truncated_on_coarser_array_dtype(self):
        days = np.array(["2025-01-01", "2025-01-02"], dtype="datetime64[D]")
        dt = _make_dt({"MetaData": {"day": ((LocationKey,), days)}})

        res_eq = VariableBoundsFilter(
            {"variable": "MetaData/day", "eq": datetime.datetime(2025, 1, 2, 12, 0)}
        ).apply(dt)
        assert res_eq["MetaData/day"].sizes[LocationKey] == 0

        res_lt = VariableBoundsFilter(
            {"variable": "MetaData/day", "lt": datetime.datetime(2025, 1, 2, 12, 0)}
        ).apply(dt)
        assert res_lt is dt

    def test_timedelta_operands(self):
        deltas = np.array([3600, 7200, 10800], dtype="timedelta64[s]")
        dt = _make_dt({"MetaData": {"lead": ((LocationKey,), deltas)}})

        res_py = VariableBoundsFilter(
            {"variable": "MetaData/lead", "ge": datetime.timedelta(hours=2)}
        ).apply(dt)
        np.testing.assert_array_equal(res_py["MetaData/lead"].values, deltas[1:])

        res_pd = VariableBoundsFilter(
            {"variable": "MetaData/lead", "eq": pd.Timedelta("2h")}
        ).apply(dt)
        np.testing.assert_array_equal(res_pd["MetaData/lead"].values, deltas[1:2])

        res_str = VariableBoundsFilter(
            {"variable": "MetaData/lead", "ge": "2h"}
        ).apply(dt)
        np.testing.assert_array_equal(res_str["MetaData/lead"].values, deltas[1:])


# ---------------------------------------------------------------------------
# Channel bounds and multi-channel combination
# ---------------------------------------------------------------------------


class TestChannels:
    def test_positive_negative_and_multi_channel_conditions(self):
        bt = np.array([[200.0, 300.0], [250.0, 290.0], [260.0, 280.0]])
        qc = np.array([0, 0, 1])
        dt = _make_dt(
            {
                "ObsValue": {"bt": ((LocationKey, "Channel"), bt)},
                "EffectiveQC": {"qc": ((LocationKey,), qc)},
            }
        )
        flt = VariableBoundsFilter(
            {
                "conditions": [
                    {"variable": "ObsValue/bt", "channel": 0, "ge": 250.0},
                    {"variable": "ObsValue/bt", "channel": -1, "le": 290.0},
                    {"variable": "EffectiveQC/qc", "eq": 0},
                ]
            }
        )
        result = flt.apply(dt)
        np.testing.assert_array_equal(result["ObsValue/bt"].values, bt[1:2])

    @pytest.mark.parametrize("ch", [np.int64(0), np.int32(-1)])
    def test_accepts_numpy_integer_channel(self, ch):
        bt = np.array([[200.0, 300.0], [250.0, 290.0]])
        dt = _make_dt({"ObsValue": {"bt": ((LocationKey, "Channel"), bt)}})
        result = VariableBoundsFilter(
            {"variable": "ObsValue/bt", "channel": ch, "ge": 250.0}
        ).apply(dt)
        expected = bt[1:2] if ch == 0 else bt
        np.testing.assert_array_equal(result["ObsValue/bt"].values, expected)

    @pytest.mark.parametrize("bad_ch", [2, -3])
    def test_out_of_range_channel_raises_index_error(self, bad_ch):
        bt = np.zeros((3, 2))
        dt = _make_dt({"ObsValue": {"bt": ((LocationKey, "Channel"), bt)}})
        flt = VariableBoundsFilter(
            {"variable": "ObsValue/bt", "channel": bad_ch, "gt": 0.0}
        )
        with pytest.raises(IndexError, match=r"ObsValue/bt.*Channel.*size 2"):
            flt.apply(dt)

    def test_empty_channel_dim_raises_index_error(self):
        bt = np.zeros((3, 0))
        dt = _make_dt({"ObsValue": {"bt": ((LocationKey, "Channel"), bt)}})
        flt = VariableBoundsFilter(
            {"variable": "ObsValue/bt", "channel": 0, "gt": 0.0}
        )
        with pytest.raises(IndexError, match=r"size 0"):
            flt.apply(dt)

    def test_channel_error_messages_and_hints(self):
        dt = _make_dt(
            {
                "ObsValue": {
                    "t": ((LocationKey,), np.array([270.0, 280.0])),
                    "bt": ((LocationKey, "Channel"), np.zeros((2, 2))),
                    "freq": (("Channel",), np.array([10.0, 20.0])),
                }
            }
        )
        with pytest.raises(ValueError, match="has no 'Channel' dimension"):
            VariableBoundsFilter(
                {"variable": "ObsValue/t", "channel": 0, "gt": 0.0}
            ).apply(dt)

        with pytest.raises(ValueError, match="Specify 'channel'"):
            VariableBoundsFilter({"variable": "ObsValue/bt", "gt": 0.0}).apply(dt)

        with pytest.raises(ValueError) as exc_info:
            VariableBoundsFilter({"variable": "ObsValue/freq", "gt": 0.0}).apply(dt)
        assert "Specify 'channel'" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Error handling in _evaluate_condition and apply
# ---------------------------------------------------------------------------


class TestErrors:
    def test_missing_variable_raises_readable_lookup_error(self):
        dt = _make_dt({"ObsValue": {"t": ((LocationKey,), np.array([270.0]))}})
        flt = VariableBoundsFilter(
            {"variable": "EffectiveQC/stationPressure", "eq": 0}
        )
        with pytest.raises(LookupError) as exc_info:
            flt.apply(dt)
        msg = str(exc_info.value)
        assert msg.startswith("VariableBoundsFilter:")
        assert "EffectiveQC/stationPressure" in msg
        assert "'variables'" in msg

    def test_group_node_raises_value_error(self):
        dt = _make_dt({"ObsValue": {"t": ((LocationKey,), np.array([270.0]))}})
        with pytest.raises(ValueError, match="must refer to a DataArray"):
            VariableBoundsFilter({"variable": "ObsValue", "gt": 0.0}).apply(dt)

    def test_incompatible_operand_type_raises_value_error(self):
        dt = _make_dt({"MetaData": {"name": ((LocationKey,), np.array(["a", "b"]))}})
        with pytest.raises(
            ValueError, match=r"incompatible with variable 'MetaData/name'"
        ):
            VariableBoundsFilter({"variable": "MetaData/name", "min": 5}).apply(dt)

    def test_failing_condition_among_several_names_right_variable_eager(self):
        dt = _make_dt(
            {
                "ObsValue": {"t": ((LocationKey,), np.array([260.0, 280.0]))},
                "MetaData": {"name": ((LocationKey,), np.array(["a", "b"]))},
                "EffectiveQC": {"qc": ((LocationKey,), np.array([0, 1]))},
            }
        )
        flt = VariableBoundsFilter(
            {
                "conditions": [
                    {"variable": "ObsValue/t", "gt": 250.0},
                    {"variable": "MetaData/name", "min": 5},
                    {"variable": "EffectiveQC/qc", "eq": 0},
                ]
            }
        )
        with pytest.raises(ValueError) as exc_info:
            flt.apply(dt)
        msg = str(exc_info.value)
        assert "'MetaData/name'" in msg
        assert "'ObsValue/t'" not in msg
        assert "'EffectiveQC/qc'" not in msg

    def test_compute_type_error_pinpoints_variable_and_channel(self, monkeypatch):
        dt = _make_dt(
            {
                "ObsValue": {
                    "t": ((LocationKey,), np.array([260.0, 280.0])),
                    "bt": (
                        (LocationKey, "Channel"),
                        np.array([[200.0, 250.0], [210.0, 260.0]]),
                    ),
                },
                "EffectiveQC": {"qc": ((LocationKey,), np.array([0, 1]))},
            }
        )
        flt = VariableBoundsFilter(
            {
                "conditions": [
                    {"variable": "ObsValue/t", "gt": 250.0},
                    {"variable": "ObsValue/bt", "channel": 1, "gt": 200.0},
                    {"variable": "EffectiveQC/qc", "eq": 0},
                ]
            }
        )

        real_compute = xr.DataArray.compute
        calls = {"n": 0}

        def _fake_compute(self, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TypeError("combined boom")
            if calls["n"] == 3:
                raise TypeError("channel 1 boom")
            return real_compute(self, *args, **kwargs)

        monkeypatch.setattr(xr.DataArray, "compute", _fake_compute)

        with pytest.raises(ValueError) as exc_info:
            flt.apply(dt)
        msg = str(exc_info.value)
        assert "variable 'ObsValue/bt' (channel 1)" in msg
        assert "'ObsValue/t'" not in msg
        assert "'EffectiveQC/qc'" not in msg
        assert isinstance(exc_info.value.__cause__, TypeError)
        assert "channel 1 boom" in str(exc_info.value.__cause__)

    def test_compute_type_error_reraises_when_not_reproducible(self, monkeypatch):
        dt = _make_dt(
            {
                "ObsValue": {"t": ((LocationKey,), np.array([260.0, 280.0]))},
                "EffectiveQC": {"qc": ((LocationKey,), np.array([0, 1]))},
            }
        )
        flt = VariableBoundsFilter(
            {
                "conditions": [
                    {"variable": "ObsValue/t", "gt": 250.0},
                    {"variable": "EffectiveQC/qc", "eq": 0},
                ]
            }
        )

        real_compute = xr.DataArray.compute
        original = TypeError("combined only")
        calls = {"n": 0}

        def _fake_compute(self, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise original
            return real_compute(self, *args, **kwargs)

        monkeypatch.setattr(xr.DataArray, "compute", _fake_compute)

        with pytest.raises(TypeError) as exc_info:
            flt.apply(dt)
        assert exc_info.value is original

    def test_direct_evaluate_condition_without_operator_raises_value_error(self):
        dt = _make_dt({"ObsValue": {"t": ((LocationKey,), np.array([270.0]))}})
        with pytest.raises(ValueError, match="at least one operator"):
            _evaluate_condition(dt, {"variable": "ObsValue/t"})


# ---------------------------------------------------------------------------
# Integration with apply.py (variables chained before variable_bounds)
# ---------------------------------------------------------------------------


class _NoOpTimeWindowFilter(AndFilter):
    preserves_index = True

    @classmethod
    def _validate(cls, arg):
        pass

    def apply(self, dt: xr.DataTree) -> xr.DataTree:
        return dt


class TestApplyIntegration:
    def _patch_time_window(self, monkeypatch):
        real_make_filter = apply_mod.make_filter

        def _fake_make_filter(name, kwargs):
            if name == "time_window":
                return _NoOpTimeWindowFilter(kwargs)
            return real_make_filter(name, kwargs)

        monkeypatch.setattr(apply_mod, "make_filter", _fake_make_filter)

    @staticmethod
    def _make_apply_dt() -> xr.DataTree:
        n_loc = 2
        groups: dict[str, dict[str, tuple[tuple[str, ...], np.ndarray]]] = {
            "ObsValue": {"t": ((LocationKey,), np.array([260.0, 280.0]))},
            "EffectiveQC": {"qc": ((LocationKey,), np.array([0, 1]))},
        }
        root_vars: dict[str, tuple[tuple[str, ...], np.ndarray]] = {}
        mandatory = [
            (
                TimeKey,
                np.array(
                    ["2025-01-02T00:00:00", "2025-01-02T06:00:00"],
                    dtype="datetime64[ns]",
                ),
            ),
            (LatitudeKey, np.array([30.0, 40.0])),
            (LongitudeKey, np.array([-80.0, -70.0])),
            (TimeIndexKey, np.arange(n_loc)),
            (SortedTimeKey, np.arange(n_loc)),
        ]
        for key, values in mandatory:
            group, _, var = key.strip("/").rpartition("/")
            if group:
                groups.setdefault(group, {})[var] = ((LocationKey,), values)
            else:
                root_vars[var] = ((LocationKey,), values)

        nodes: dict[str, xr.Dataset] = {
            "/": xr.Dataset(root_vars, coords={LocationKey: np.arange(n_loc)})
        }
        for group, variables in groups.items():
            nodes[f"/{group}"] = xr.Dataset(variables)
        return xr.DataTree.from_dict(nodes)

    def test_variables_filter_dropping_bounds_var_raises_lookup_error(
        self, monkeypatch
    ):
        self._patch_time_window(monkeypatch)
        dt = self._make_apply_dt()
        # Put variable_bounds first to confirm apply.py still reorders variables ahead of it.
        filters = [
            {"variable_bounds": {"variable": "EffectiveQC/qc", "eq": 0}},
            {"variables": ["ObsValue/t"]},
        ]
        with pytest.raises(LookupError, match=r"EffectiveQC/qc.*'variables'"):
            apply_mod.apply(
                dt,
                np.datetime64("2025-01-01"),
                np.datetime64("2025-01-03"),
                filters=filters,
            )

    def test_variables_filter_including_bounds_var_succeeds(self, monkeypatch):
        self._patch_time_window(monkeypatch)
        dt = self._make_apply_dt()
        filters = [
            {"variable_bounds": {"variable": "EffectiveQC/qc", "eq": 0}},
            {"variables": ["ObsValue/t", "EffectiveQC/qc"]},
        ]
        result = apply_mod.apply(
            dt,
            np.datetime64("2025-01-01"),
            np.datetime64("2025-01-03"),
            filters=filters,
        )
        np.testing.assert_array_equal(result["ObsValue/t"].values, [260.0])
        np.testing.assert_array_equal(result["EffectiveQC/qc"].values, [0])

# ---------------------------------------------------------------------------
# All-pass, empty selection, and inherited root Location coordinates
# ---------------------------------------------------------------------------


class TestSelectionBehavior:
    def test_all_pass_returns_exact_input_datatree(self):
        dt = _make_dt({"ObsValue": {"t": ((LocationKey,), np.array([270.0, 280.0]))}})
        result = VariableBoundsFilter({"variable": "ObsValue/t", "gt": 200.0}).apply(
            dt
        )
        assert result is dt

    def test_already_empty_datatree_returns_exact_input(self):
        dt = _make_dt(
            {"ObsValue": {"t": ((LocationKey,), np.array([], dtype=np.float32))}}
        )
        result = VariableBoundsFilter({"variable": "ObsValue/t", "gt": 200.0}).apply(
            dt
        )
        assert result is dt

    def test_empty_selection_preserves_schema(self):
        da = xr.DataArray(
            np.array([270.0, 280.0], dtype=np.float32),
            dims=(LocationKey,),
            attrs={"units": "K"},
        )
        dt = xr.DataTree.from_dict({"/ObsValue": xr.Dataset({"t": da})})
        result = VariableBoundsFilter({"variable": "ObsValue/t", "gt": 500.0}).apply(
            dt
        )
        out = result["ObsValue/t"]
        assert out.sizes[LocationKey] == 0
        assert out.dtype == np.float32
        assert out.dims == (LocationKey,)
        assert out.attrs == {"units": "K"}

    def test_inherited_root_location_coordinate_preserved(self):
        dt = _make_dt(
            {
                "ObsValue": {"t": ((LocationKey,), np.array([270.0, 280.0, 290.0]))},
                "Static": {"version": (("Item",), np.array([1, 2]))},
            },
            location_coord=np.array([10, 20, 30]),
        )
        result = VariableBoundsFilter({"variable": "ObsValue/t", "ge": 280.0}).apply(
            dt
        )
        np.testing.assert_array_equal(result[LocationKey].values, [20, 30])
        np.testing.assert_array_equal(result["ObsValue/t"].values, [280.0, 290.0])
        assert LocationKey not in result["ObsValue"].to_dataset(inherit=False).coords
        np.testing.assert_array_equal(result["Static/version"].values, [1, 2])


# ---------------------------------------------------------------------------
# Lazy Dask evaluation
# ---------------------------------------------------------------------------


class TestLazyDaskEvaluation:
    def test_single_compute_no_duplicate_chunk_loads_and_output_stays_lazy(self):
        dask = pytest.importorskip("dask")
        da = pytest.importorskip("dask.array")
        from dask.callbacks import Callback

        loads = {"count": 0}

        @dask.delayed
        def _load_chunk(data):
            loads["count"] += 1
            return data

        raw = np.array([260.0, 275.0, 285.0, 300.0])
        chunks = [
            da.from_delayed(_load_chunk(raw[i : i + 2]), shape=(2,), dtype=raw.dtype)
            for i in range(0, len(raw), 2)
        ]
        lazy_temp = da.concatenate(chunks)
        dt = _make_dt({"ObsValue": {"t": ((LocationKey,), lazy_temp)}})

        # _evaluate_condition must stay lazy without triggering any chunk load
        mask = _evaluate_condition(dt, {"variable": "ObsValue/t", "gt": 270.0})
        assert isinstance(mask.data, da.Array)
        assert loads["count"] == 0

        class _ComputeCounter(Callback):
            def __init__(self):
                self.starts = 0

            def _start(self, dsk):
                self.starts += 1

        flt = VariableBoundsFilter(
            {
                "conditions": [
                    {"variable": "ObsValue/t", "ge": 275.0},
                    {"variable": "ObsValue/t", "le": 285.0},
                ]
            }
        )
        with _ComputeCounter() as counter:
            result = flt.apply(dt)

        assert counter.starts == 1
        assert loads["count"] == 2  # 2 chunks loaded once each across 2 conditions
        assert isinstance(result["ObsValue/t"].data, da.Array)
        np.testing.assert_array_equal(result["ObsValue/t"].values, [275.0, 285.0])

    def test_dask_bytes_and_object_stay_lazy_until_compute(self):
        da = pytest.importorskip("dask.array")

        s_arr = da.from_array(
            np.array([b"caf\xc3\xa9", b"tea", b"bad\xff"], dtype="S8"), chunks=2
        )
        o_arr = da.from_array(np.array(["a", None, "c"], dtype=object), chunks=2)
        dt = _make_dt(
            {
                "MetaData": {
                    "s": ((LocationKey,), s_arr),
                    "o": ((LocationKey,), o_arr),
                }
            }
        )
        s_mask = _evaluate_condition(dt, {"variable": "MetaData/s", "eq": "café"})
        o_mask = _evaluate_condition(dt, {"variable": "MetaData/o", "gt": "a"})
        assert isinstance(s_mask.data, da.Array)
        assert isinstance(o_mask.data, da.Array)

    def test_dask_object_incompatible_operand_raises_value_error_on_compute(self):
        da = pytest.importorskip("dask.array")

        o_arr = da.from_array(np.array(["a", 5, "c"], dtype=object), chunks=2)
        dt = _make_dt({"MetaData": {"o": ((LocationKey,), o_arr)}})
        with pytest.raises(ValueError, match=r"variable 'MetaData/o'"):
            VariableBoundsFilter({"variable": "MetaData/o", "gt": "b"}).apply(dt)

    def test_dask_failing_condition_among_several_names_right_variable(self):
        da = pytest.importorskip("dask.array")

        dt = _make_dt(
            {
                "ObsValue": {
                    "t": (
                        (LocationKey,),
                        da.from_array(np.array([260.0, 280.0, 290.0]), chunks=2),
                    )
                },
                "MetaData": {
                    "bad": (
                        (LocationKey,),
                        da.from_array(np.array(["a", 5, "c"], dtype=object), chunks=2),
                    )
                },
                "EffectiveQC": {
                    "qc": ((LocationKey,), da.from_array(np.array([0, 0, 1]), chunks=2))
                },
            }
        )
        flt = VariableBoundsFilter(
            {
                "conditions": [
                    {"variable": "ObsValue/t", "gt": 250.0},
                    {"variable": "MetaData/bad", "gt": "b"},
                    {"variable": "EffectiveQC/qc", "eq": 0},
                ]
            }
        )
        with pytest.raises(ValueError) as exc_info:
            flt.apply(dt)
        msg = str(exc_info.value)
        assert "variable 'MetaData/bad'" in msg
        assert "'ObsValue/t'" not in msg
        assert "'EffectiveQC/qc'" not in msg
