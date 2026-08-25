"""Assertions on what the shredder actually emits for a scenario's metadata layer.

These exist because a key-spelling mismatch let `scm:referenceScenario` and
`scm:baselineScenario` go unwritten indefinitely: `add_scenario_metadata` looked
for `reference_scenario` / `referenceScenario`, while every blueprint produced by
`ScenarioManager.export_blueprint_yaml()` records `reference_scenario_id`. The
lookup never matched, nothing raised, and the triples simply never appeared.

A write-only predicate cannot be caught by any test that only exercises the read
path, so these assert the emitted graph directly.
"""

from __future__ import annotations

from rdflib import Graph, URIRef

from src.ingestion.cesdm_yaml_to_ttl import (
    BASELINE_SCENARIO_KEYS,
    FDB,
    REFERENCE_SCENARIO_KEYS,
    SCM,
    add_scenario_metadata,
    first_present,
)

GRAPH_URI = "http://energy.ethz.ch/graph/dataset/dataset_test123"


def _emit(metadata, scenario_id="sub_test", is_baseline=False) -> Graph:
    g = Graph()
    add_scenario_metadata(g, scenario_id, metadata, GRAPH_URI, is_baseline)
    return g


def _one(graph: Graph, subject: URIRef, predicate):
    objects = list(graph.objects(subject, predicate))
    return objects[0] if objects else None


class TestParentLinksAreEmitted:
    """The regression this file exists for."""

    def test_reference_scenario_id_is_the_spelling_scenariomanager_emits(self):
        g = _emit({"reference_scenario_id": "baseline_SC_NT_SY_2030_WY_2009"})
        subject = URIRef(f"{FDB}sub_test")
        assert _one(g, subject, SCM.referenceScenario) == URIRef(
            f"{FDB}baseline_SC_NT_SY_2030_WY_2009"
        )

    def test_baseline_scenario_id_is_the_spelling_scenariomanager_emits(self):
        g = _emit({"baseline_scenario_id": "baseline_root"})
        subject = URIRef(f"{FDB}sub_test")
        assert _one(g, subject, SCM.baselineScenario) == URIRef(f"{FDB}baseline_root")

    def test_a_realistic_scenariomanager_blueprint_emits_both_links(self):
        """The exact metadata block export_blueprint_yaml() produces."""
        g = _emit(
            {
                "scenario_id": "sub_demo_test",
                "reference_scenario_id": "baseline_SC_NT_SY_2030_WY_2009",
                "baseline_scenario_id": "baseline_SC_NT_SY_2030_WY_2009",
                "target_year": 2035,
                "modifications_count": 3,
            },
            scenario_id="sub_demo_test",
        )
        subject = URIRef(f"{FDB}sub_demo_test")
        assert _one(g, subject, SCM.referenceScenario) is not None
        assert _one(g, subject, SCM.baselineScenario) is not None


class TestEverySupportedSpellingResolves:
    """Both spellings are genuinely in circulation: the *_id form comes from
    ScenarioManager, the bare form from this module's own CLI flags."""

    def test_all_reference_spellings(self):
        for key in REFERENCE_SCENARIO_KEYS:
            g = _emit({key: "parent_x"})
            subject = URIRef(f"{FDB}sub_test")
            assert _one(g, subject, SCM.referenceScenario) == URIRef(f"{FDB}parent_x"), (
                f"reference key {key!r} did not produce a triple"
            )

    def test_all_baseline_spellings(self):
        for key in BASELINE_SCENARIO_KEYS:
            g = _emit({key: "root_x"})
            subject = URIRef(f"{FDB}sub_test")
            assert _one(g, subject, SCM.baselineScenario) == URIRef(f"{FDB}root_x"), (
                f"baseline key {key!r} did not produce a triple"
            )

    def test_id_spelling_wins_when_several_are_present(self):
        g = _emit({"reference_scenario_id": "wins", "reference_scenario": "loses"})
        subject = URIRef(f"{FDB}sub_test")
        assert _one(g, subject, SCM.referenceScenario) == URIRef(f"{FDB}wins")


class TestAbsentAndEmptyValues:
    def test_no_parent_keys_emits_no_parent_triples(self):
        g = _emit({"scenario_id": "standalone"})
        subject = URIRef(f"{FDB}sub_test")
        assert _one(g, subject, SCM.referenceScenario) is None
        assert _one(g, subject, SCM.baselineScenario) is None

    def test_empty_string_is_not_a_parent(self):
        """An empty value must not produce a triple pointing at the FDB root."""
        g = _emit({"reference_scenario_id": ""})
        subject = URIRef(f"{FDB}sub_test")
        assert _one(g, subject, SCM.referenceScenario) is None


class TestUnconditionalMetadata:
    """Guards the triples that were always written, so a future refactor of the
    parent lookup cannot quietly drop them."""

    def test_graph_uri_always_points_at_the_system_graph(self):
        g = _emit({})
        subject = URIRef(f"{FDB}sub_test")
        assert _one(g, subject, SCM.graphURI) == URIRef(GRAPH_URI)

    def test_baseline_and_sub_scenario_are_typed_distinctly(self):
        from rdflib import RDF

        baseline = _emit({}, scenario_id="base_a", is_baseline=True)
        sub = _emit({}, scenario_id="sub_a", is_baseline=False)
        assert _one(baseline, URIRef(f"{FDB}base_a"), RDF.type) == SCM.BaselineScenario
        assert _one(sub, URIRef(f"{FDB}sub_a"), RDF.type) == SCM.SubScenario


class TestFirstPresentHelper:
    def test_returns_first_non_empty_in_key_order(self):
        assert first_present({"b": "second", "a": "first"}, ("a", "b")) == "first"

    def test_skips_empty_values_rather_than_returning_them(self):
        assert first_present({"a": "", "b": "value"}, ("a", "b")) == "value"

    def test_returns_none_when_nothing_matches(self):
        assert first_present({"other": "x"}, ("a", "b")) is None

    def test_coerces_to_str(self):
        assert first_present({"a": 2030}, ("a",)) == "2030"
