"""Teardown must clean up scenario state — without touching another project's.

`DELETE /versioning/repository` originally purged catalog triples where the
*dataset* node was subject or object. A scenario node is a different subject, so
per-scenario graphs (`graph/scenario/{id}`) and the scenario metadata layer in
the catalog were never removed and became unreferenced on every project deletion.

The subtlety that makes this dangerous to fix naively: a scenario graph URI has
no repository segment, so two projects using the same `scenario_id` write into
the same graph and it accumulates one `energy:inRepository` stamp per owner.
Dropping it outright would delete a live project's metadata. These tests pin both
branches — sole owner drops, shared owner retains.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

SCEN_BASE = "http://energy.ethz.ch/graph/scenario/"


class _FakeFuseki:
    """Records every update issued so the test can assert on what was destroyed."""

    def __init__(self, dataset_ids=(), scenario_owners=None):
        self._dataset_ids = list(dataset_ids)
        # {scenario_id: number of distinct owning repositories}
        self._scenario_owners = scenario_owners or {}
        self.updates: list[str] = []

    async def execute_query(self, sparql: str):
        if "energy:inRepository ?owner" in sparql:
            return {"results": {"bindings": [
                {"g": {"value": f"{SCEN_BASE}{sid}"}, "owners": {"value": str(n)}}
                for sid, n in self._scenario_owners.items()
            ]}}
        return {"results": {"bindings": [
            {"dataset_id": {"value": d}} for d in self._dataset_ids
        ]}}

    async def execute_update(self, sparql: str):
        self.updates.append(sparql)

    # -- assertions helpers -------------------------------------------------
    def dropped_graphs(self):
        return [u.split("<")[1].split(">")[0]
                for u in self.updates if u.strip().startswith("DROP SILENT GRAPH")]

    def unstamped(self):
        return [u for u in self.updates if "DELETE DATA" in u and "inRepository" in u]

    def purged_metadata_for(self):
        return [u for u in self.updates
                if "ScenarioManagement#" in u and u.strip().startswith("PREFIX")
                and "DELETE {" in u]


async def _teardown(fuseki, repository="proj-a", monkeypatch=None):
    from src.gateway.routers import versioning as v
    monkeypatch.setattr(v, "delete_repository", lambda repo: None)
    monkeypatch.setattr(v, "delete_minio_bucket", lambda repo: 0)
    return await v.delete_repository_endpoint(
        confirm=repository, fuseki=fuseki, repository=repository
    )


class TestSoleOwnerIsCleanedUp:
    @pytest.mark.asyncio
    async def test_solely_owned_scenario_graph_is_dropped(self, monkeypatch):
        f = _FakeFuseki(dataset_ids=["dataset_a"], scenario_owners={"only_mine": 1})
        report = await _teardown(f, monkeypatch=monkeypatch)
        assert f"{SCEN_BASE}only_mine" in f.dropped_graphs()
        assert report.scenario_graphs_dropped == 1
        assert report.scenario_graphs_retained == 0

    @pytest.mark.asyncio
    async def test_its_catalog_metadata_layer_is_purged_too(self, monkeypatch):
        f = _FakeFuseki(dataset_ids=[], scenario_owners={"only_mine": 1})
        await _teardown(f, monkeypatch=monkeypatch)
        purges = [u for u in f.updates if "ScenarioManagement#only_mine" in u]
        assert purges, "the scenario metadata layer in the catalog was not purged"

    @pytest.mark.asyncio
    async def test_dataset_system_graphs_are_still_dropped(self, monkeypatch):
        """The original behaviour must survive the addition."""
        f = _FakeFuseki(dataset_ids=["dataset_a"], scenario_owners={})
        report = await _teardown(f, monkeypatch=monkeypatch)
        assert "http://energy.ethz.ch/graph/dataset/dataset_a" in f.dropped_graphs()
        assert report.graphs_dropped == 1


class TestSharedScenarioIsNotDestroyed:
    """The reason this fix is not a one-line DROP."""

    @pytest.mark.asyncio
    async def test_shared_graph_is_never_dropped(self, monkeypatch):
        f = _FakeFuseki(dataset_ids=[], scenario_owners={"shared_one": 3})
        report = await _teardown(f, monkeypatch=monkeypatch)
        assert f"{SCEN_BASE}shared_one" not in f.dropped_graphs()
        assert report.scenario_graphs_dropped == 0
        assert report.scenario_graphs_retained == 1

    @pytest.mark.asyncio
    async def test_shared_graph_loses_only_this_projects_stamp(self, monkeypatch):
        f = _FakeFuseki(dataset_ids=[], scenario_owners={"shared_one": 2})
        await _teardown(f, monkeypatch=monkeypatch)
        unstamps = f.unstamped()
        assert len(unstamps) == 1
        assert '"proj-a"' in unstamps[0]
        assert "shared_one" in unstamps[0]

    @pytest.mark.asyncio
    async def test_shared_scenario_metadata_is_left_alone(self, monkeypatch):
        """Catalog metadata carries no repository stamp, so it can only be
        removed once sole ownership is established. Shared => hands off."""
        f = _FakeFuseki(dataset_ids=[], scenario_owners={"shared_one": 2})
        await _teardown(f, monkeypatch=monkeypatch)
        assert not [u for u in f.updates
                    if "ScenarioManagement#shared_one" in u and "DELETE {" in u]

    @pytest.mark.asyncio
    async def test_retention_is_reported_not_silent(self, monkeypatch):
        f = _FakeFuseki(dataset_ids=[], scenario_owners={"shared_one": 2})
        report = await _teardown(f, monkeypatch=monkeypatch)
        assert any("shared_one" in w and "retained" in w for w in report.warnings)


class TestMixedAndEmpty:
    @pytest.mark.asyncio
    async def test_mixed_ownership_is_handled_per_scenario(self, monkeypatch):
        f = _FakeFuseki(dataset_ids=[],
                        scenario_owners={"mine": 1, "shared": 2, "mine2": 1})
        report = await _teardown(f, monkeypatch=monkeypatch)
        assert report.scenario_graphs_dropped == 2
        assert report.scenario_graphs_retained == 1
        dropped = f.dropped_graphs()
        assert f"{SCEN_BASE}shared" not in dropped
        assert f"{SCEN_BASE}mine" in dropped and f"{SCEN_BASE}mine2" in dropped

    @pytest.mark.asyncio
    async def test_project_with_no_scenarios_is_a_no_op(self, monkeypatch):
        f = _FakeFuseki(dataset_ids=["dataset_a"], scenario_owners={})
        report = await _teardown(f, monkeypatch=monkeypatch)
        assert report.scenario_graphs_dropped == 0
        assert report.scenario_graphs_retained == 0

    @pytest.mark.asyncio
    async def test_confirm_mismatch_still_changes_nothing(self, monkeypatch):
        from fastapi import HTTPException
        from src.gateway.routers import versioning as v
        f = _FakeFuseki(dataset_ids=["dataset_a"], scenario_owners={"mine": 1})
        with pytest.raises(HTTPException) as err:
            await v.delete_repository_endpoint(
                confirm="wrong-name", fuseki=f, repository="proj-a"
            )
        assert err.value.status_code == 400
        assert f.updates == []
