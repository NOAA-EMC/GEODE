from typing import Any

import xarray as xr


class ValidationError(Exception):
    def __init__(self, filter_type: str, msg: str):
        self.filter_type = filter_type
        super().__init__(f"{filter_type}: {msg}")


class FilterBase:
    # True if the filter reads /Index; apply() rebuilds a stale index first.
    uses_index = False
    # True if /Index is still valid after the filter (or keeps it valid itself).
    preserves_index = False

    def __init__(self, arg: Any):
        self._validate(arg)
        self.arg = arg

    @classmethod
    def _validate(cls, arg: Any) -> None:
        raise NotImplementedError()

    @classmethod
    def _validation_error(cls, msg: str) -> None:
        raise ValidationError(filter_type=cls.__name__, msg=msg)

    @classmethod
    def _warning(cls, msg: str) -> None:
        import warnings

        warnings.warn(f"{cls.__name__}: {msg}")


class MetaDataFilter(FilterBase):
    def apply(self, dt: xr.DataTree) -> xr.DataTree:
        raise NotImplementedError()


class IndexFilter(FilterBase):
    def apply(self, dt: xr.DataTree) -> xr.DataTree:
        raise NotImplementedError()


class TemporalFilter(FilterBase):
    def make_mask(self, dt: xr.DataTree) -> xr.DataArray:
        raise NotImplementedError()


class GeographicFilter(FilterBase):
    def make_mask(self, dt: xr.DataTree) -> xr.DataArray:
        raise NotImplementedError()


class TransformFilter(FilterBase):
    def apply(self, dt: xr.DataTree) -> xr.DataTree:
        raise NotImplementedError()



class FilterOperation:
    pass


class OrOperation(FilterOperation):
    pass


class AndOperation(FilterOperation):
    pass

