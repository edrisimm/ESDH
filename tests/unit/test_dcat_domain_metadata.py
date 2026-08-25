"""First-class DCAT/QUDT predicates for energy domain metadata.

Covers `_build_dcat_metadata_triples` and its wiring into
`build_dataset_sparql`. Pure string construction — no stack required.
"""

import pytest

from src.gateway.services.rdf_builder import (
    _build_dcat_metadata_triples,
    _build_keywords,
    _iri_or_literal,
    build_dataset_sparql,
)

FULL_META = {
    "carrier": "solar",
    "unit": "W/m2",
    "temporal_resolution": "PT1H",
    "spatial_coverage": "CH",
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "publisher": "JRC PVGIS",
    "source": "https://re.jrc.ec.europa.eu/api/v5_2/seriescalc",
    "theme": "energy",
    "measurement_type": "irradiance",
    "temporal_start": "2020-01-01T00:00:00Z",
    "temporal_end": "2020-12-31T23:00:00Z",
    "keywords": ["irradiation", "ghi"],
}


def _sparql(**overrides) -> str:
    kwargs = dict(
        dataset_id="dataset_abc", filename="CH_solar.csv", owner="FEN-team",
        version="1.0", branch="dev-2024", description="", lakefs_uri="lakefs://x",
        commit_sha="sha", fmt="csv", file_size=10, checksum="ck",
        validation_status="passed", validation_warning_count=0, entity_counts={},
        ingested_at="2026-01-01T00:00:00Z", repository="raw-energy-timeseries",
    )
    kwargs.update(overrides)
    return build_dataset_sparql(**kwargs)


class TestStandardsAlignment:
    """Each field maps onto a published vocabulary, not an invented predicate."""

    @pytest.mark.parametrize(
        "expected",
        [
            'energy:energyCarrier "solar"',
            'qudt:hasUnit "W/m2"',
            'dcat:temporalResolution "PT1H"^^xsd:duration',
            'dcterms:spatial "CH"',
            'dcterms:publisher "JRC PVGIS"',
            'dcat:theme "energy"',
            'energy:measurementType "irradiance"',
        ],
    )
    def test_predicate_emitted(self, expected):
        assert expected in _build_dcat_metadata_triples("dataset_abc", FULL_META)

    def test_temporal_resolution_is_typed_as_duration(self):
        """DCAT 3 types temporalResolution as xsd:duration, not a bare string."""
        out = _build_dcat_metadata_triples("d", {"temporal_resolution": "PT15M"})
        assert '"PT15M"^^xsd:duration' in out


class TestIriOrLiteral:
    @pytest.mark.parametrize(
        "value", ["https://example.org/l", "http://x.y", "doi:10.5281/z", "urn:uuid:1"]
    )
    def test_urls_become_dereferenceable_iris(self, value):
        assert _iri_or_literal(value) == f"<{value}>"

    def test_free_text_stays_a_literal(self):
        assert _iri_or_literal("CC-BY-4.0") == '"CC-BY-4.0"'

    def test_licence_url_is_an_iri_in_context(self):
        out = _build_dcat_metadata_triples("d", FULL_META)
        assert "dcterms:license <https://creativecommons.org/licenses/by/4.0/>" in out


class TestTemporalCoverage:
    def test_period_of_time_node_is_minted(self):
        out = _build_dcat_metadata_triples("dataset_abc", FULL_META)
        assert "dcterms:temporal energy:dataset_abc_period" in out
        assert "energy:dataset_abc_period a dcterms:PeriodOfTime" in out

    def test_start_and_end_are_typed_datetimes(self):
        out = _build_dcat_metadata_triples("dataset_abc", FULL_META)
        assert 'dcat:startDate "2020-01-01T00:00:00Z"^^xsd:dateTime' in out
        assert 'dcat:endDate "2020-12-31T23:00:00Z"^^xsd:dateTime' in out

    def test_open_ended_period_is_allowed(self):
        out = _build_dcat_metadata_triples("d", {"temporal_start": "2020-01-01T00:00:00Z"})
        assert "dcat:startDate" in out and "dcat:endDate" not in out

    def test_no_period_node_without_dates(self):
        assert "PeriodOfTime" not in _build_dcat_metadata_triples("d", {"carrier": "wind"})


class TestKeywordBridging:
    """Domain fields stay findable by free text without learning the vocabulary."""

    def test_carrier_and_unit_become_keywords(self):
        kws = _build_keywords({}, None, "csv", "text/csv", FULL_META)
        assert "solar" in kws and "W/m2" in kws

    def test_explicit_caller_keywords_are_honoured(self):
        """The gap that previously forced everything through description matching."""
        kws = _build_keywords({}, None, "csv", "text/csv", FULL_META)
        assert "irradiation" in kws and "ghi" in kws

    def test_a_single_string_keyword_is_accepted(self):
        kws = _build_keywords({}, None, "csv", "text/csv", {"keywords": "solo"})
        assert "solo" in kws

    def test_keywords_remain_deduplicated(self):
        kws = _build_keywords({}, None, "csv", "text/csv", FULL_META)
        assert len(kws) == len(set(kws))

    def test_accrual_periodicity_is_not_a_keyword(self):
        """Update frequency is metadata, not a search term."""
        kws = _build_keywords({}, None, "csv", "text/csv", {"accrual_periodicity": "irregular"})
        assert "irregular" not in kws


class TestBuildDatasetSparqlIntegration:
    def test_metadata_reaches_the_catalog_write(self):
        sparql = _sparql(dcat_metadata=FULL_META)
        assert 'energy:energyCarrier "solar"' in sparql
        assert 'qudt:hasUnit "W/m2"' in sparql

    def test_single_insert_data_preserves_atomicity(self):
        """Enrichment must not split the catalog write into multiple calls."""
        assert _sparql(dcat_metadata=FULL_META).count("INSERT DATA") == 1

    def test_qudt_prefix_is_declared(self):
        assert "PREFIX qudt:" in _sparql(dcat_metadata=FULL_META)

    def test_omitting_metadata_changes_nothing(self):
        """Uploads without domain metadata stay byte-identical to before."""
        assert _sparql(dcat_metadata=None) == _sparql(dcat_metadata={})

    def test_partial_metadata_emits_only_what_was_given(self):
        sparql = _sparql(dcat_metadata={"carrier": "wind"})
        assert 'energy:energyCarrier "wind"' in sparql
        assert "qudt:hasUnit" not in sparql

    def test_values_are_escaped(self):
        sparql = _sparql(dcat_metadata={"publisher": 'Ac"me, Inc'})
        assert 'Ac\\"me' in sparql

    def test_repository_stamp_survives(self):
        assert 'energy:inRepository "raw-energy-timeseries"' in _sparql(dcat_metadata=FULL_META)


# ═══════════════════════════════════════════════════════════════════════════
# Extensibility: the catalog must not need a code change per new field.
#
# The first cut hardcoded ten shorthand fields and silently dropped everything
# else — 18/18 fields from seven real energy sub-domains vanished with no error.
# These tests pin the three escape hatches that fixed it, and the validation
# that keeps them from becoming an injection surface.
# ═══════════════════════════════════════════════════════════════════════════

from src.gateway.services.rdf_builder import (  # noqa: E402
    MetadataValidationError,
    _render_value,
    _resolve_predicate,
)


class TestOpenVocabulary:
    """Any predicate, from any vocabulary, without touching rdf_builder."""

    @pytest.mark.parametrize(
        "key,expected",
        [
            ("carrier", "energy:energyCarrier"),          # curated alias
            ("dcterms:conformsTo", "dcterms:conformsTo"),  # CURIE, declared prefix
            ("qudt:hasQuantityKind", "qudt:hasQuantityKind"),
            ("energy:biddingZone", "energy:biddingZone"),
            ("<http://example.org/o#archetype>", "<http://example.org/o#archetype>"),
        ],
    )
    def test_key_forms_resolve(self, key, expected):
        assert _resolve_predicate(key) == expected

    @pytest.mark.parametrize(
        "meta",
        [
            {"energy:biddingZone": "DE-LU"},                      # electricity market
            {"energy:voltageLevel": {"value": 380, "datatype": "xsd:double"}},  # grid
            {"dcterms:source": {"iri": "https://cds.climate.copernicus.eu"}},   # weather
            {"energy:gwpHorizon": "GWP100"},                      # emissions
            {"<http://example.org/o#archetype>": "SFH-1980"},     # custom vocabulary
            {"prov:hadPrimarySource": {"iri": "https://zenodo.org/record/1"}},
        ],
    )
    def test_previously_dropped_domains_now_land(self, meta):
        out = _build_dcat_metadata_triples("d", meta)
        assert out.strip(), f"{meta} produced no triples"


class TestNoSilentLoss:
    """An unrenderable field must fail loudly, never disappear."""

    @pytest.mark.parametrize(
        "bad",
        [
            {"bidding_zone": "DE-LU"},        # bare unknown key — the old silent drop
            {"nope:x": "1"},                  # undeclared prefix
            {"<not an iri>": "1"},            # malformed IRI
            {"dcterms:bad name": "1"},        # invalid local name
            {"dcterms:x": {"datatype": "xsd:string"}},  # mapping without a value
            {"dcterms:x": {"value": 1, "datatype": "not a datatype"}},
            {"dcterms:x": {"iri": "not-a-url"}},
        ],
    )
    def test_rejected_with_a_clear_error(self, bad):
        with pytest.raises(MetadataValidationError):
            _build_dcat_metadata_triples("d", bad)

    def test_unknown_key_error_lists_the_alternatives(self):
        with pytest.raises(MetadataValidationError) as err:
            _resolve_predicate("bidding_zone")
        text = str(err.value)
        assert "CURIE" in text and "full IRI" in text

    def test_undeclared_prefix_error_names_the_declared_ones(self):
        with pytest.raises(MetadataValidationError) as err:
            _resolve_predicate("nope:x")
        assert "dcterms" in str(err.value) and "qudt" in str(err.value)


class TestMultiValuedAndTyped:
    def test_list_becomes_one_triple_per_item(self):
        """Previously a list was stringified into one bogus literal."""
        out = _build_dcat_metadata_triples("d", {"theme": ["energy", "climate"]})
        assert out.count("dcat:theme") == 2
        assert '"energy"' in out and '"climate"' in out
        assert "['energy'" not in out

    def test_explicit_datatype_is_honoured(self):
        out = _build_dcat_metadata_triples(
            "d", {"energy:voltageLevel": {"value": 380, "datatype": "xsd:double"}}
        )
        assert '"380"^^xsd:double' in out

    def test_forced_iri_value(self):
        out = _build_dcat_metadata_triples("d", {"dcterms:source": {"iri": "https://x.org/1"}})
        assert "<https://x.org/1>" in out

    def test_curated_default_datatype_still_applies(self):
        out = _build_dcat_metadata_triples("d", {"temporal_resolution": "PT1H"})
        assert '"PT1H"^^xsd:duration' in out

    def test_empty_items_in_a_list_are_skipped(self):
        out = _build_dcat_metadata_triples("d", {"theme": ["energy", "", None]})
        assert out.count("dcat:theme") == 1


class TestInjectionSafety:
    """Caller text reaches a predicate position, so validation must be strict."""

    @pytest.mark.parametrize(
        "key",
        ['a" . energy:d energy:pwn "y', "dcterms:x;DROP", "<http://a b>", "dcterms:x y"],
    )
    def test_malicious_keys_are_rejected(self, key):
        with pytest.raises(MetadataValidationError):
            _resolve_predicate(key)

    def test_malicious_value_is_escaped_into_one_literal(self):
        out = _build_dcat_metadata_triples(
            "d", {"dcterms:ok": 'v" . energy:d energy:pwn "z'}
        )
        assert len([ln for ln in out.splitlines() if ln.strip()]) == 1
        assert '\\"' in out

    def test_full_update_still_parses_as_sparql(self):
        """Authoritative check — a real parser, not substring matching."""
        rdflib_parser = pytest.importorskip("rdflib.plugins.sparql.parser")
        sparql = _sparql(dcat_metadata={"dcterms:ok": 'v" . energy:d energy:pwn "z'})
        rdflib_parser.parseUpdate(sparql)  # raises on malformed output


class TestRenderValue:
    def test_scalar_url_becomes_an_iri(self):
        assert _render_value("https://x.org") == "<https://x.org>"

    def test_scalar_text_becomes_a_literal(self):
        assert _render_value("solar") == '"solar"'
