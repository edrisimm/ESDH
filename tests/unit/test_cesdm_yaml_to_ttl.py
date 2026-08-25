"""Unit tests for src/ingestion/cesdm_yaml_to_ttl.py - no Docker required."""

from pathlib import Path
from types import SimpleNamespace

import pytest

BASELINE_YAML = Path(__file__).parents[2] / (
    "cesdm/data/scenarios/baseline_baseline_SC_NT_SY_2030_WY_2009.yaml"
)
SUB_YAML = Path(__file__).parents[2] / (
    "cesdm/data/scenarios/sub_sub_SC_DE_SY_2030_WY_2009.yaml"
)

GRAPH_CATALOG = "http://energy.ethz.ch/graph/catalog"


# ---------------------------------------------------------------------------
# detect_envelope
# ---------------------------------------------------------------------------


def test_detect_envelope_with_both_keys():
    from src.ingestion.cesdm_yaml_to_ttl import detect_envelope

    data = {
        "scenario_metadata": {"scenario_id": "s1"},
        "scenario_content": {"EnergyCarrier": {}},
    }
    meta, content = detect_envelope(data)
    assert meta == {"scenario_id": "s1"}
    assert "EnergyCarrier" in content


def test_detect_envelope_content_only():
    from src.ingestion.cesdm_yaml_to_ttl import detect_envelope

    data = {"scenario_content": {"ElectricityNode": {}}}
    meta, content = detect_envelope(data)
    assert meta == {}
    assert "ElectricityNode" in content


def test_detect_envelope_bare_mapping():
    from src.ingestion.cesdm_yaml_to_ttl import detect_envelope

    data = {"ElectricityNode": {"node_a": {}}}
    meta, content = detect_envelope(data)
    assert meta == {}
    assert "ElectricityNode" in content


# ---------------------------------------------------------------------------
# detect_content_format
# ---------------------------------------------------------------------------


def test_detect_content_format_flat():
    from src.ingestion.cesdm_yaml_to_ttl import detect_content_format

    content = {"EnergyCarrier": {"carrier.electricity": {}}}
    assert detect_content_format(content) == "flat"


def test_detect_content_format_delta_added():
    from src.ingestion.cesdm_yaml_to_ttl import detect_content_format

    content = {"added_components": {"ElectricityNode": {}}}
    assert detect_content_format(content) == "delta"


def test_detect_content_format_delta_modified():
    from src.ingestion.cesdm_yaml_to_ttl import detect_content_format

    content = {"modified_components": {"ElectricityNode": {}}}
    assert detect_content_format(content) == "delta"


def test_detect_content_format_empty():
    from src.ingestion.cesdm_yaml_to_ttl import detect_content_format

    assert detect_content_format({}) == "flat"


# ---------------------------------------------------------------------------
# dataset_graph_uri
# ---------------------------------------------------------------------------


def test_dataset_graph_uri_format():
    from src.ingestion.cesdm_yaml_to_ttl import dataset_graph_uri

    uri = dataset_graph_uri("dataset_abc123")
    assert uri.startswith("http://energy.ethz.ch/graph/dataset/")
    assert "dataset_abc123" in uri


# ---------------------------------------------------------------------------
# build_shred_sparql (requires fixture files + rdflib)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not BASELINE_YAML.exists(), reason="baseline fixture not found")
def test_build_shred_sparql_baseline():
    from src.ingestion.cesdm_yaml_to_ttl import build_shred_sparql, load_yaml

    raw = load_yaml(BASELINE_YAML)
    sparql, stats = build_shred_sparql(
        raw,
        "dataset_test001",
        metadata_graph_uri=GRAPH_CATALOG,
    )
    assert "INSERT DATA" in sparql
    assert isinstance(stats["metadata_triples"], int)
    assert isinstance(stats["system_triples"], int)
    assert stats["system_triples"] > 0


@pytest.mark.skipif(not SUB_YAML.exists(), reason="sub-scenario fixture not found")
def test_build_shred_sparql_sub_scenario():
    from src.ingestion.cesdm_yaml_to_ttl import build_shred_sparql, load_yaml

    raw = load_yaml(SUB_YAML)
    sparql, stats = build_shred_sparql(
        raw,
        "dataset_sub001",
        metadata_graph_uri=GRAPH_CATALOG,
    )
    assert "INSERT DATA" in sparql


# ---------------------------------------------------------------------------
# build_model_stub_sparql
# ---------------------------------------------------------------------------


def test_build_model_stub_sparql_emits_triples():
    from src.ingestion.cesdm_yaml_to_ttl import build_model_stub_sparql

    model = SimpleNamespace(
        entities={
            "ElectricityNode": {"node_a": {}, "node_b": {}},
            "EnergyCarrier": {"carrier.electricity": {}},
        }
    )
    sparql, stats = build_model_stub_sparql(model, "dataset_stub001", GRAPH_CATALOG)
    assert "INSERT DATA" in sparql
    assert stats["metadata_triples"] == 0
    assert stats["system_triples"] > 0


def test_build_model_stub_sparql_empty_model():
    from src.ingestion.cesdm_yaml_to_ttl import build_model_stub_sparql

    model = SimpleNamespace(entities={})
    sparql, stats = build_model_stub_sparql(model, "dataset_empty", GRAPH_CATALOG)
    assert "INSERT DATA" in sparql
    assert stats["system_triples"] == 0


def test_build_model_stub_sparql_skips_empty_class():
    from src.ingestion.cesdm_yaml_to_ttl import build_model_stub_sparql

    model = SimpleNamespace(
        entities={"ElectricityNode": {}, "EnergyCarrier": {"e1": {}}}
    )
    sparql, stats = build_model_stub_sparql(model, "dataset_partial", GRAPH_CATALOG)
    # Only EnergyCarrier has entities; ElectricityNode is empty and should be skipped
    assert stats["system_triples"] > 0
