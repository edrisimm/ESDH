"""Scenario parents resolve through the catalog, not only the gateway's disk.

Before this, `file_reference_loader` globbed SCENARIO_BASE_DIR on the gateway's
own filesystem. A scenario *published to ESDH* was therefore unusable as a
parent: Researcher C could discover B's blueprint in the catalog, cite it
correctly, and inflation would still refuse. Multi-researcher chaining only
worked if someone also hand-copied blueprints onto a shared mount.
"""

from unittest.mock import MagicMock, patch

import pytest

from src.gateway.services.scenario_inflation import (
    catalog_reference_loader,
    chained_reference_loader,
)


def _sparql_response(stored_in=None):
    bindings = [{"storedIn": {"value": stored_in}}] if stored_in else []
    resp = MagicMock()
    resp.json.return_value = {"results": {"bindings": bindings}}
    resp.raise_for_status.return_value = None
    return resp


BLUEPRINT = b"scenario_metadata:\n  scenario_id: b\nscenario_content:\n  ElectricalBus: {}\n"


class TestCatalogLoader:
    def test_resolves_a_published_scenario(self):
        with patch("src.gateway.services.scenario_inflation.requests.post",
                   return_value=_sparql_response("lakefs://repo-a/main/raw/ds_1/b.yaml")), \
             patch("src.gateway.services.scenario_inflation.read_object",
                   return_value=BLUEPRINT) as read:
            found = catalog_reference_loader("repo-a")("b")
        assert found["scenario_metadata"]["scenario_id"] == "b"
        # storedIn must be split into (repo, ref, key) correctly — a key with
        # slashes must survive intact.
        read.assert_called_once_with("repo-a", "main", "raw/ds_1/b.yaml")

    def test_unpublished_scenario_returns_none(self):
        with patch("src.gateway.services.scenario_inflation.requests.post",
                   return_value=_sparql_response(None)):
            assert catalog_reference_loader("repo-a")("missing") is None

    def test_query_is_repository_scoped(self):
        """One project must not resolve a parent out of another's catalog."""
        with patch("src.gateway.services.scenario_inflation.requests.post",
                   return_value=_sparql_response(None)) as post:
            catalog_reference_loader("repo-a")("b")
        sent = post.call_args.kwargs["data"]["query"]
        assert 'energy:inRepository "repo-a"' in sent
        assert 'energy:definesScenario "b"' in sent

    def test_superseded_blueprints_are_excluded(self):
        with patch("src.gateway.services.scenario_inflation.requests.post",
                   return_value=_sparql_response(None)) as post:
            catalog_reference_loader("repo-a")("b")
        assert "supersededBy" in post.call_args.kwargs["data"]["query"]

    def test_fuseki_failure_degrades_to_none(self):
        """A catalog outage must fall through to the next loader, not explode."""
        with patch("src.gateway.services.scenario_inflation.requests.post",
                   side_effect=RuntimeError("fuseki down")):
            assert catalog_reference_loader("repo-a")("b") is None

    def test_unreadable_object_returns_none(self):
        with patch("src.gateway.services.scenario_inflation.requests.post",
                   return_value=_sparql_response("lakefs://repo-a/main/raw/ds_1/b.yaml")), \
             patch("src.gateway.services.scenario_inflation.read_object",
                   side_effect=RuntimeError("gone")):
            assert catalog_reference_loader("repo-a")("b") is None

    def test_malformed_stored_in_returns_none(self):
        with patch("src.gateway.services.scenario_inflation.requests.post",
                   return_value=_sparql_response("not-a-lakefs-uri")):
            assert catalog_reference_loader("repo-a")("b") is None


class TestChainedLoader:
    def test_first_hit_wins(self):
        first = MagicMock(return_value={"scenario_metadata": {"scenario_id": "x"}})
        second = MagicMock(return_value={"scenario_metadata": {"scenario_id": "y"}})
        got = chained_reference_loader(first, second)("x")
        assert got["scenario_metadata"]["scenario_id"] == "x"
        second.assert_not_called()

    def test_falls_through_to_the_filesystem(self):
        """The pre-existing SCENARIO_BASE_DIR workflow must keep working."""
        catalog = MagicMock(return_value=None)
        disk = MagicMock(return_value={"scenario_metadata": {"scenario_id": "y"}})
        assert chained_reference_loader(catalog, disk)("y") is not None
        disk.assert_called_once_with("y")

    def test_none_loaders_are_skipped(self):
        """SCENARIO_BASE_DIR may be unset — the catalog alone must still work."""
        catalog = MagicMock(return_value={"scenario_metadata": {"scenario_id": "z"}})
        assert chained_reference_loader(catalog, None)("z") is not None

    def test_all_miss_returns_none(self):
        assert chained_reference_loader(MagicMock(return_value=None), None)("q") is None


class TestDefinesScenarioStamp:
    """Only the blueprint itself is marked — not companions bound to it."""

    def _sparql(self, **kw):
        from src.gateway.services.rdf_builder import build_dataset_sparql
        base = dict(
            dataset_id="ds1", filename="f.yaml", owner="o", version="1", branch="main",
            description="", lakefs_uri="lakefs://r/main/raw/ds1/f.yaml", commit_sha="c",
            fmt="yaml", file_size=1, checksum="k", validation_status="passed",
            validation_warning_count=0, entity_counts={}, ingested_at="2026-01-01T00:00:00Z",
            repository="r",
        )
        base.update(kw)
        return build_dataset_sparql(**base)

    def test_blueprint_is_stamped(self):
        assert 'energy:definesScenario "sub_b"' in self._sparql(defines_scenario="sub_b")

    def test_companion_is_not_stamped(self):
        assert "energy:definesScenario" not in self._sparql()
