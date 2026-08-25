"""Unit tests for src/gateway/services/rdf_builder.py - no Docker required."""

from src.gateway.services.rdf_builder import (
    GRAPH_CATALOG,
    build_dataset_sparql,
    build_lineage_sparql,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BASE_ARGS = dict(
    dataset_id="dataset_abc123",
    filename="scenario.yaml",
    owner="alice",
    version="1.0",
    branch="main",
    description="Test scenario",
    lakefs_uri="lakefs://energy-repository/main/raw/dataset_abc123/scenario.yaml",
    commit_sha="abc123",
    fmt="yaml",
    file_size=1024,
    checksum="deadbeef" * 8,
    validation_status="passed",
    validation_warning_count=0,
    entity_counts={"ElectricityNode": 3, "EnergyCarrier": 1},
    ingested_at="2026-06-19T10:00:00Z",
    repository="project-alpha",
)


# ---------------------------------------------------------------------------
# build_dataset_sparql
# ---------------------------------------------------------------------------


def test_build_dataset_sparql_returns_string():
    sparql = build_dataset_sparql(**_BASE_ARGS)
    assert isinstance(sparql, str)
    assert len(sparql) > 0


def test_build_dataset_sparql_contains_prefixes():
    sparql = build_dataset_sparql(**_BASE_ARGS)
    assert "PREFIX dcat:" in sparql
    assert "PREFIX prov:" in sparql
    assert "PREFIX energy:" in sparql


def test_build_dataset_sparql_contains_dataset_id():
    sparql = build_dataset_sparql(**_BASE_ARGS)
    assert "dataset_abc123" in sparql


def test_build_dataset_sparql_contains_insert_data():
    sparql = build_dataset_sparql(**_BASE_ARGS)
    assert "INSERT DATA" in sparql
    assert f"GRAPH <{GRAPH_CATALOG}>" in sparql


def test_build_dataset_sparql_entity_counts_present():
    sparql = build_dataset_sparql(**_BASE_ARGS)
    assert "ElectricityNode" in sparql
    assert "EnergyCarrier" in sparql


def test_build_dataset_sparql_escapes_special_chars():
    args = {
        **_BASE_ARGS,
        "filename": 'file "with" quotes.yaml',
        "description": "line1\nline2",
    }
    sparql = build_dataset_sparql(**args)
    assert '\\"with\\"' in sparql
    assert "\n" not in sparql.split("INSERT DATA")[1].split("GRAPH")[1].split("{")[0]


def test_build_dataset_sparql_with_scenario_metadata():
    meta = {
        "scenario_id": "sc_test",
        "scenario_name": "Test Scenario",
        "author": "alice",
        "created_at": "2026-06-19T10:00:00Z",
        "version": "1.0",
        "description": "A test",
        "system": {"target_year": 2030, "geographic_region": "CH"},
    }
    sparql = build_dataset_sparql(**{**_BASE_ARGS, "scenario_metadata": meta})
    assert "sc_test" in sparql
    assert "targetYear" in sparql


def test_build_dataset_sparql_with_flat_scenario_metadata():
    # Matches the real YAML layout where system fields are at the top level
    # of scenario_metadata (no nested "system" sub-dict).
    meta = {
        "scenario_id": "sc_flat",
        "scenario_name": "Flat Layout Scenario",
        "author": "bob",
        "target_year": 2035,
        "geographic_region": "Pan-European",
        "temporal_resolution": "Hourly",
    }
    sparql = build_dataset_sparql(**{**_BASE_ARGS, "scenario_metadata": meta})
    assert "sc_flat" in sparql
    assert "targetYear" in sparql
    assert "2035" in sparql
    assert "geographicRegion" in sparql


def test_build_dataset_sparql_no_scenario_metadata():
    sparql = build_dataset_sparql(**{**_BASE_ARGS, "scenario_metadata": None})
    assert "INSERT DATA" in sparql


# ---------------------------------------------------------------------------
# build_dataset_sparql — repository is mandatory, no legacy fallback
# ---------------------------------------------------------------------------


def test_build_dataset_sparql_requires_repository():
    args = {k: v for k, v in _BASE_ARGS.items() if k != "repository"}
    import pytest

    with pytest.raises(TypeError):
        build_dataset_sparql(**args)


def test_build_dataset_sparql_rejects_blank_repository():
    import pytest

    with pytest.raises(ValueError):
        build_dataset_sparql(**{**_BASE_ARGS, "repository": "   "})


def test_build_dataset_sparql_always_stamps_in_repository():
    sparql = build_dataset_sparql(**_BASE_ARGS)
    assert 'energy:inRepository "project-alpha"' in sparql
    assert "owl:sameAs" in sparql
    assert (
        "http://energy.ethz.ch/resource/repository/project-alpha/dataset/dataset_abc123"
        in sparql
    )


# ---------------------------------------------------------------------------
# build_dataset_sparql — explicit scenario_ids (many-to-many binding)
# ---------------------------------------------------------------------------


def test_build_dataset_sparql_single_explicit_scenario_id():
    sparql = build_dataset_sparql(**{**_BASE_ARGS, "scenario_ids": ["sc_explicit"]})
    assert sparql.count("energy:belongsToScenario") == 1
    assert "scenario_sc_explicit" in sparql


def test_build_dataset_sparql_multiple_scenario_ids_produces_multiple_triples():
    sparql = build_dataset_sparql(
        **{**_BASE_ARGS, "scenario_ids": ["sc_2030", "sc_2035", "sc_2040"]}
    )
    assert sparql.count("energy:belongsToScenario") == 3
    assert "scenario_sc_2030" in sparql
    assert "scenario_sc_2035" in sparql
    assert "scenario_sc_2040" in sparql


def test_build_dataset_sparql_explicit_ids_override_metadata_scenario():
    meta = {"scenario_id": "sc_from_meta", "scenario_name": "From metadata"}
    sparql = build_dataset_sparql(
        **{**_BASE_ARGS, "scenario_metadata": meta, "scenario_ids": ["sc_override"]}
    )
    # Explicit IDs override the auto-extracted one for catalog link triples
    assert "scenario_sc_override" in sparql
    assert sparql.count("energy:belongsToScenario") == 1
    # Rich scenario graph is still written from metadata
    assert "scenarioName" in sparql


def test_build_dataset_sparql_empty_scenario_ids_writes_no_link_triples():
    sparql = build_dataset_sparql(**{**_BASE_ARGS, "scenario_ids": []})
    assert "belongsToScenario" not in sparql


def test_build_dataset_sparql_scenario_ids_none_falls_back_to_metadata():
    meta = {"scenario_id": "sc_fallback"}
    sparql = build_dataset_sparql(
        **{**_BASE_ARGS, "scenario_metadata": meta, "scenario_ids": None}
    )
    assert "scenario_sc_fallback" in sparql
    assert sparql.count("energy:belongsToScenario") == 1


# ---------------------------------------------------------------------------
# build_lineage_sparql
# ---------------------------------------------------------------------------


def test_build_lineage_sparql_returns_tuple():
    sparql, activity_id = build_lineage_sparql(
        dataset_id="dataset_out",
        derived_from=["dataset_in1", "dataset_in2"],
        run_id=None,
        owner="bob",
        ingested_at="2026-06-19T10:00:00Z",
    )
    assert isinstance(sparql, str)
    assert isinstance(activity_id, str)


def test_build_lineage_sparql_contains_prov_triples():
    sparql, _ = build_lineage_sparql(
        dataset_id="dataset_out",
        derived_from=["dataset_in1"],
        run_id=None,
        owner="bob",
        ingested_at="2026-06-19T10:00:00Z",
    )
    assert "prov:wasDerivedFrom" in sparql
    assert "prov:wasGeneratedBy" in sparql
    assert "prov:used" in sparql
    assert "dataset_in1" in sparql
    assert "dataset_out" in sparql


def test_build_lineage_sparql_run_id_used_as_activity():
    _, activity_id = build_lineage_sparql(
        dataset_id="dataset_out",
        derived_from=["dataset_in1"],
        run_id="sim_run_42",
        owner="bob",
        ingested_at="2026-06-19T10:00:00Z",
    )
    assert "sim_run_42" in activity_id


def test_build_lineage_sparql_fallback_activity_id():
    _, activity_id = build_lineage_sparql(
        dataset_id="dataset_out",
        derived_from=["dataset_in1"],
        run_id=None,
        owner="bob",
        ingested_at="2026-06-19T10:00:00Z",
    )
    assert "dataset_out" in activity_id


def test_build_lineage_sparql_multiple_sources():
    sparql, _ = build_lineage_sparql(
        dataset_id="dataset_out",
        derived_from=["src_a", "src_b", "src_c"],
        run_id=None,
        owner="bob",
        ingested_at="2026-06-19T10:00:00Z",
    )
    assert sparql.count("prov:wasDerivedFrom") == 3
    assert sparql.count("prov:used") == 3
