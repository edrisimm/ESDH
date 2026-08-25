"""Catalog discovery enrichment: contextual title, description, dcat:keyword.

These cover `build_dataset_sparql` and its helpers in
`src/gateway/services/rdf_builder.py`. Everything is a pure string build, so no
Fuseki, LakeFS or Docker stack is required.
"""

import pytest

from src.gateway.services.rdf_builder import (
    _build_contextual_title,
    _build_description,
    _build_keywords,
    _top_entity_classes,
    build_dataset_sparql,
)

ENTITY_COUNTS = {
    "HydroGenerationUnit": 7,
    "Interconnector": 8,
    "GeographicalRegion": 5,
    "ThermalGenerationUnit": 4,
    "ReservoirStorageUnit": 6,
}

SCENARIO_META = {
    "geographic_region": "Switzerland, Germany, France, Italy, Austria",
    "target_year": 2030,
}


def _sparql(**overrides) -> str:
    kwargs = dict(
        dataset_id="dataset_abc123",
        filename="ch_neighbours_2030.yaml",
        owner="FEN-team",
        version="1.0",
        branch="run-1",
        description="",
        lakefs_uri="lakefs://repo/run-1/raw/dataset_abc123/ch_neighbours_2030.yaml",
        commit_sha="deadbeef",
        fmt="yaml",
        file_size=1024,
        checksum="abc",
        validation_status="passed",
        validation_warning_count=0,
        entity_counts=ENTITY_COUNTS,
        ingested_at="2026-08-18T00:00:00Z",
        repository="project-tutorial-ch-neighbours",
    )
    kwargs.update(overrides)
    return build_dataset_sparql(**kwargs)


class TestTopEntityClasses:
    def test_orders_by_descending_count(self):
        assert _top_entity_classes(ENTITY_COUNTS, 3) == [
            ("Interconnector", 8),
            ("HydroGenerationUnit", 7),
            ("ReservoirStorageUnit", 6),
        ]

    def test_ties_broken_alphabetically_for_determinism(self):
        tied = {"Bravo": 2, "Alpha": 2, "Charlie": 1}
        assert _top_entity_classes(tied, 2) == [("Alpha", 2), ("Bravo", 2)]

    def test_empty_counts_yield_empty_list(self):
        assert _top_entity_classes({}, 3) == []


class TestContextualTitle:
    def test_filename_is_always_present(self):
        title = _build_contextual_title("ch_neighbours_2030.yaml", ENTITY_COUNTS, None)
        assert "ch_neighbours_2030.yaml" in title

    def test_includes_top_three_classes_with_counts(self):
        title = _build_contextual_title("f.yaml", ENTITY_COUNTS, None)
        assert "Interconnector(8)" in title
        assert "HydroGenerationUnit(7)" in title
        assert "ReservoirStorageUnit(6)" in title
        # Fourth-ranked class is excluded to keep titles short.
        assert "ThermalGenerationUnit" not in title

    def test_appends_region_and_year_when_known(self):
        title = _build_contextual_title("f.yaml", ENTITY_COUNTS, SCENARIO_META)
        assert "Switzerland" in title
        assert "2030" in title

    def test_degrades_to_bare_filename_without_entities(self):
        assert _build_contextual_title("f.yaml", {}, None) == "f.yaml"


class TestDescription:
    def test_caller_description_is_never_overwritten(self):
        text = _build_description("My careful description", ENTITY_COUNTS, None)
        assert text.startswith("My careful description")
        assert "Contains" not in text

    def test_generated_when_caller_supplied_none(self):
        text = _build_description("", ENTITY_COUNTS, None)
        assert "Contains" in text
        assert "8 Interconnector" in text

    def test_region_appended_to_caller_description(self):
        text = _build_description("Mine", ENTITY_COUNTS, SCENARIO_META)
        assert text.startswith("Mine")
        assert "geographic region: Switzerland" in text

    def test_empty_everything_yields_empty_string(self):
        assert _build_description("", {}, None) == ""


class TestKeywords:
    def test_entity_class_names_become_keywords(self):
        kws = _build_keywords(ENTITY_COUNTS, None, "yaml", "application/yaml")
        assert "HydroGenerationUnit" in kws
        assert "ReservoirStorageUnit" in kws
        assert "Interconnector" in kws

    def test_region_split_into_lowercase_tokens_plus_full_string(self):
        kws = _build_keywords(ENTITY_COUNTS, SCENARIO_META, "yaml", "application/yaml")
        for country in ("switzerland", "germany", "france", "italy", "austria"):
            assert country in kws
        assert SCENARIO_META["geographic_region"] in kws

    def test_target_year_and_format_included(self):
        kws = _build_keywords(ENTITY_COUNTS, SCENARIO_META, "yaml", "application/yaml")
        assert "2030" in kws
        assert "yaml" in kws
        assert "application/yaml" in kws

    def test_keywords_are_deduplicated_and_stable(self):
        kws = _build_keywords(ENTITY_COUNTS, SCENARIO_META, "yaml", "application/yaml")
        assert len(kws) == len(set(kws))
        assert kws == _build_keywords(
            ENTITY_COUNTS, SCENARIO_META, "yaml", "application/yaml"
        )

    def test_nothing_is_hardcoded_for_an_unrelated_model(self):
        kws = _build_keywords({"SolarGenerationUnit": 1}, None, "csv", "text/csv")
        assert "SolarGenerationUnit" in kws
        assert not any("switzerland" in k.lower() for k in kws)


class TestBuildDatasetSparql:
    def test_emits_one_dcat_keyword_triple_per_keyword(self):
        sparql = _sparql(scenario_metadata=SCENARIO_META)
        assert sparql.count("dcat:keyword") == len(
            _build_keywords(ENTITY_COUNTS, SCENARIO_META, "yaml", "application/yaml")
        )

    def test_hydro_and_switzerland_are_both_searchable(self):
        """The exact signal SECTION 8 [a] of the CH example needs."""
        sparql = _sparql(scenario_metadata=SCENARIO_META)
        assert 'dcat:keyword "HydroGenerationUnit"' in sparql
        assert 'dcat:keyword "switzerland"' in sparql

    def test_exact_filename_preserved_under_energy_filename(self):
        """The uniqueness key reads energy:fileName, so it must stay verbatim."""
        sparql = _sparql()
        assert 'energy:fileName "ch_neighbours_2030.yaml"' in sparql

    def test_title_is_enriched_but_still_contains_the_filename(self):
        sparql = _sparql()
        assert 'dcat:title "ch_neighbours_2030.yaml ·' in sparql

    def test_entity_class_triples_still_emitted(self):
        """The deterministic /catalog/datasets filter depends on these."""
        sparql = _sparql()
        for cls_name in ENTITY_COUNTS:
            assert f'energy:containsEntityClass "{cls_name}"' in sparql

    def test_repository_stamp_survives_enrichment(self):
        sparql = _sparql()
        assert 'energy:inRepository "project-tutorial-ch-neighbours"' in sparql

    def test_single_insert_data_block_preserves_atomicity(self):
        """Enrichment must not split the catalog write into multiple calls."""
        assert _sparql(scenario_metadata=SCENARIO_META).count("INSERT DATA") == 1

    def test_keywords_are_escaped(self):
        sparql = _sparql(
            scenario_metadata={"geographic_region": 'Ain"jection, Zone'},
        )
        assert 'Ain\\"jection' in sparql

    def test_repository_still_required(self):
        with pytest.raises(ValueError):
            _sparql(repository="")
