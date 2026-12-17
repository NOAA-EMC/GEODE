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
from geode.data.keys import LocationKey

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

    @pytest.mark.parametrize("op", ["min", "max", "eq", "ne", "gt", "ge", "lt", "le"])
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
            VariableBoundsFilter({"variable": "ObsValue/t", "not_in": [1, missing_val]})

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
            VariableBoundsFilter({"variable": "MetaData/name", "min": b"z", "max": "b"})
        with pytest.raises(ValidationError, match="lower bound .* exceeds upper bound"):
            VariableBoundsFilter({"variable": "MetaData/name", "between": [b"z", "b"]})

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
        dt = _make_dt({"ObsValue": {"x": ((LocationKey,), np.array([1.0, 2.0, 3.0]))}})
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
        result = VariableBoundsFilter({"variable": "MetaData/station", **kwargs}).apply(
            dt
        )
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
