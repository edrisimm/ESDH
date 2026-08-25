"""Unit tests for src/gateway/services/scenario_inflation.py - no Docker required."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

BASELINE_YAML = Path(__file__).parents[2] / (
    "cesdm/data/scenarios/baseline_baseline_SC_NT_SY_2030_WY_2009.yaml"
)
SUB_YAML = Path(__file__).parents[2] / (
    "cesdm/data/scenarios/sub_sub_SC_DE_SY_2030_WY_2009.yaml"
)

GRAPH_CATALOG = "http://energy.ethz.ch/graph/catalog"


def _load(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


# ---------------------------------------------------------------------------
# is_sub_scenario
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not BASELINE_YAML.exists(), reason="baseline fixture not found")
def test_is_sub_scenario_baseline_is_false():
    from src.gateway.services.scenario_inflation import is_sub_scenario

    raw = _load(BASELINE_YAML)
    assert not is_sub_scenario(raw)


@pytest.mark.skipif(not SUB_YAML.exists(), reason="sub-scenario fixture not found")
def test_is_sub_scenario_delta_is_true():
    from src.gateway.services.scenario_inflation import is_sub_scenario

    raw = _load(SUB_YAML)
    assert is_sub_scenario(raw)


def test_is_sub_scenario_explicit_delta():
    from src.gateway.services.scenario_inflation import is_sub_scenario

    raw = {
        "scenario_metadata": {"scenario_id": "test"},
        "scenario_content": {"added_components": {"ElectricityNode": {"new_node": {}}}},
    }
    assert is_sub_scenario(raw)


def test_is_sub_scenario_explicit_flat():
    from src.gateway.services.scenario_inflation import is_sub_scenario

    raw = {
        "scenario_metadata": {"scenario_id": "test"},
        "scenario_content": {"ElectricityNode": {"node_a": {}}},
    }
    assert not is_sub_scenario(raw)


# ---------------------------------------------------------------------------
# _reference_id
# ---------------------------------------------------------------------------


def test_reference_id_found_by_key():
    from src.gateway.services.scenario_inflation import _reference_id

    metadata = {"reference_scenario_id": "baseline_sc_nt_2030"}
    assert _reference_id(metadata) == "baseline_sc_nt_2030"


def test_reference_id_alternate_key():
    from src.gateway.services.scenario_inflation import _reference_id

    metadata = {"referenceScenario": "baseline_sc_de_2030"}
    assert _reference_id(metadata) == "baseline_sc_de_2030"


def test_reference_id_missing():
    from src.gateway.services.scenario_inflation import _reference_id

    assert _reference_id({}) is None


# ---------------------------------------------------------------------------
# materialize_dataset_graph - baseline path (no inflation)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not BASELINE_YAML.exists(), reason="baseline fixture not found")
def test_materialize_baseline_returns_sparql():
    from src.gateway.services.scenario_inflation import materialize_dataset_graph

    raw = _load(BASELINE_YAML)
    sparql, stats = materialize_dataset_graph(
        raw,
        dataset_id="dataset_test_base",
        blueprint_path=str(BASELINE_YAML),
        catalog_graph=GRAPH_CATALOG,
        reference_loader=None,
    )
    assert "INSERT DATA" in sparql
    assert isinstance(stats, dict)


# ---------------------------------------------------------------------------
# materialize_dataset_graph - sub-scenario with reference resolved
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (BASELINE_YAML.exists() and SUB_YAML.exists()), reason="fixture files not found"
)
def test_materialize_sub_scenario_with_mock_inflated():
    from src.gateway.services.scenario_inflation import materialize_dataset_graph

    baseline_raw = _load(BASELINE_YAML)

    # reference_loader returns the baseline
    reference_loader = MagicMock(return_value=baseline_raw)

    # stub scenario_manager so we don't need the full toolbox side-loaded
    fake_content = {"ElectricityNode": {"node_inflated": {}}}
    with patch(
        "src.gateway.services.scenario_inflation._import_scenario_manager"
    ) as mock_sm:
        mock_sm.return_value.build_model_from_sub_scenario.return_value = fake_content
        sub_raw = _load(SUB_YAML)
        sparql, stats = materialize_dataset_graph(
            sub_raw,
            dataset_id="dataset_test_sub",
            blueprint_path=str(SUB_YAML),
            catalog_graph=GRAPH_CATALOG,
            reference_loader=reference_loader,
        )
    assert "INSERT DATA" in sparql


# ---------------------------------------------------------------------------
# materialize_dataset_graph - sub-scenario without reference raises
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not SUB_YAML.exists(), reason="sub-scenario fixture not found")
def test_materialize_sub_scenario_no_reference_raises():
    from src.gateway.services.scenario_inflation import (
        SubScenarioInflationError,
        materialize_dataset_graph,
    )

    sub_raw = _load(SUB_YAML)
    reference_loader = MagicMock(return_value=None)

    with pytest.raises(SubScenarioInflationError):
        materialize_dataset_graph(
            sub_raw,
            dataset_id="dataset_orphan",
            blueprint_path=str(SUB_YAML),
            catalog_graph=GRAPH_CATALOG,
            reference_loader=reference_loader,
        )
