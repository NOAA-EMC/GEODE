from pathlib import Path

import pytest
import yaml

from geode.data.keys import TimeKey


@pytest.mark.parametrize("mapping_name", ["synop", "temp"])
def test_wis2_time_mapping(mapping_name: str) -> None:
    """Verify each WIS2 mapping exports the observation timestamp under TimeKey."""
    mapping_path = (
        Path(__file__).resolve().parents[1]
        / "configs"
        / "bufr"
        / f"{mapping_name}.yaml"
    )
    mapping = yaml.safe_load(mapping_path.read_text())
    timestamp_fields = [
        variable["name"]
        for variable in mapping["encoder"]["variables"]
        if variable["source"] == "variables/timestamp"
    ]

    assert timestamp_fields == [TimeKey]
