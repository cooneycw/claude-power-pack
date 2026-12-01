"""Frozen before/after evidence for carrier modernization, including a red input."""
import json
from pathlib import Path

import pytest

from tests.counter_model_fixtures import fixture_graph_shape

ROOT = Path(__file__).resolve().parents[1]
ROWS = json.loads((ROOT / "docs/measurements/issue-2013-fixture-graphs.json").read_text())


@pytest.mark.parametrize("row", ROWS, ids=lambda row: row["case"])
def test_recorded_carrier_graph_keeps_edges_and_refs(row):
    assert fixture_graph_shape(row["before"]) == fixture_graph_shape(row["after"])


def test_graph_reader_refuses_a_planted_unknown_parent():
    bad = json.loads((ROOT / "tests/fixtures/counter_model/fixture_graph_bad_parent.json").read_text())
    assert "f" * 40 in bad["commits"], "known-bad fixture must plant the absent parent"
    with pytest.raises(ValueError, match="unresolved parent"):
        fixture_graph_shape(bad)
