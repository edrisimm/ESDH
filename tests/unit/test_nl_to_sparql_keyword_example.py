"""The NL→SPARQL system prompt must teach dcat:keyword correctly.

Free-text discovery only works if the translator knows dcat:keyword exists and
knows how to filter on it. The subtle part is that each keyword is a SEPARATE
literal, so a single ?kw variable can never satisfy two different search terms
at once — a prompt example that ANDs two CONTAINS over one variable would teach
the model to emit permanently-empty queries. These tests pin both facts.
"""

import re

from src.gateway.services.nl_to_sparql import _build_system_prompt

ENTITY_CLASSES = ["ElectricalBus", "HydroGenerationUnit", "ReservoirStorageUnit"]


def _prompt() -> str:
    return _build_system_prompt(ENTITY_CLASSES)


class TestKeywordPredicateDocumented:
    def test_dcat_keyword_listed_as_a_catalog_predicate(self):
        assert "dcat:keyword" in _prompt()

    def test_energy_filename_documented_alongside_enriched_title(self):
        prompt = _prompt()
        assert "energy:fileName" in prompt

    def test_keyword_guidance_mentions_geographic_regions(self):
        assert "geographic region" in _prompt().lower()


class TestWorkedExample:
    def test_a_switzerland_hydro_example_exists(self):
        prompt = _prompt().lower()
        assert "switzerland" in prompt
        assert "hydro" in prompt

    def test_example_binds_one_variable_per_search_term(self):
        """Two distinct keyword variables, not one reused for both terms."""
        prompt = _prompt()
        assert "?kwTopic" in prompt and "?kwPlace" in prompt

    def test_no_example_ands_two_contains_over_the_same_variable(self):
        """Guard against the unsatisfiable `CONTAINS(?kw,a) && CONTAINS(?kw,b)`.

        One dcat:keyword literal is one word-ish tag, so that conjunction can
        never match anything. If it ever reappears in the prompt, free-text
        search silently returns zero rows again.
        """
        prompt = _build_system_prompt(ENTITY_CLASSES)
        bad = re.compile(
            r"CONTAINS\(\s*LCASE\(\s*(\?\w+)\s*\)\s*,[^)]*\)\s*&&\s*"
            r"CONTAINS\(\s*LCASE\(\s*\1\s*\)\s*,",
            re.IGNORECASE,
        )
        assert bad.search(prompt) is None, (
            "prompt contains an unsatisfiable AND of two CONTAINS over one "
            "keyword variable"
        )

    def test_examples_stay_inside_a_named_graph(self):
        """inject_repo_filter() can only scope GRAPH blocks."""
        prompt = _prompt()
        for block in re.findall(r"```sparql(.*?)```", prompt, re.DOTALL):
            if "dcat:keyword" in block:
                assert "GRAPH" in block


class TestPromptStillRenders:
    def test_braces_are_balanced_after_format(self):
        """The prompt is an f-string template; doubling errors surface here."""
        prompt = _prompt()
        assert prompt.count("{{") == 0 and prompt.count("}}") == 0
        assert prompt.count("{") == prompt.count("}")

    def test_entity_classes_are_interpolated(self):
        assert "HydroGenerationUnit" in _prompt()

    def test_catalog_graph_iri_is_concrete(self):
        assert "http://energy.ethz.ch/graph/catalog" in _prompt()
