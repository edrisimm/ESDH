"""Multi-tenant isolation regression tests for src/gateway/routers/search.py.

Covers the confirmed CRITICAL finding from the post-commit PR review:
DELETE /scenarios/{scenario_id} performed no ownership check at all, letting
any caller who merely knew/guessed a scenario_id (a) leak cross-tenant
dependant-scenario names in the 409 body, (b) unconditionally DROP another
tenant's scenario graph, and (c) sever another tenant's dataset<->scenario
links — regardless of whether the caller's own repository had any
relationship to that scenario.

Also covers the associated WARNING: resolve_dataset/download_dataset/
delete_dataset (via _delete_dataset_from_stores) had no TestClient-level
regression test proving a cross-tenant caller gets 404, not another
tenant's data.
"""

from __future__ import annotations

from typing import Any, Dict


def _client(fake_fuseki):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.gateway.dependencies import fuseki_dep
    from src.gateway.routers import search as search_router

    app = FastAPI()
    app.include_router(search_router.router)
    app.dependency_overrides[fuseki_dep] = lambda: fake_fuseki
    return TestClient(app)


def _bindings(rows: list) -> Dict[str, Any]:
    return {"results": {"bindings": [{k: {"value": v} for k, v in row.items()} for row in rows]}}


# ---------------------------------------------------------------------------
# DELETE /scenarios/{scenario_id} — ownership gate
# ---------------------------------------------------------------------------


class _ScenarioFakeFuseki:
    """Simulates a store where scenario 'sc_shared' has exactly one active
    dataset, owned by project-alpha, and a dependant scenario that also only
    exists within project-alpha's own repository."""

    def __init__(self):
        self.update_calls: list = []

    async def execute_query(self, sparql: str):
        if 'energy:inRepository "project-alpha"' not in sparql:
            # Caller's repository owns nothing in this scenario.
            return _bindings([])
        if "?dependant" in sparql:
            return _bindings([{"dependant": "http://energy.ethz.ch/schema#scenario_sc_dependant"}])
        # datasets_sparql shape
        return _bindings([{
            "dataset": "http://energy.ethz.ch/schema#dataset_alpha1",
            "storedIn": "lakefs://project-alpha/main/raw/dataset_alpha1/f.yaml",
            "branch": "main",
        }])

    async def execute_update(self, sparql: str):
        self.update_calls.append(sparql)


class TestDeleteScenarioMultiTenantIsolation:
    def test_non_owning_repository_gets_404(self):
        fake = _ScenarioFakeFuseki()
        client = _client(fake)
        resp = client.delete(
            "/scenarios/sc_shared", headers={"X-CESDH-Repository": "project-beta"}
        )
        assert resp.status_code == 404

    def test_non_owning_repository_never_triggers_drop_or_unlink(self):
        """The scenario graph DROP and the catalog unlink must never execute
        for a caller with no ownership stake — this is the core fix."""
        fake = _ScenarioFakeFuseki()
        client = _client(fake)
        client.delete("/scenarios/sc_shared", headers={"X-CESDH-Repository": "project-beta"})
        assert fake.update_calls == []

    def test_non_owning_repository_response_leaks_no_dependant_names(self):
        fake = _ScenarioFakeFuseki()
        client = _client(fake)
        resp = client.delete(
            "/scenarios/sc_shared", headers={"X-CESDH-Repository": "project-beta"}
        )
        assert "sc_dependant" not in resp.text

    def test_owning_repository_can_still_delete_its_own_scenario(self):
        """Regression guard: the ownership gate must not break the legitimate path."""
        fake = _ScenarioFakeFuseki()
        client = _client(fake)
        resp = client.delete(
            "/scenarios/sc_shared",
            params={"force": "true"},
            headers={"X-CESDH-Repository": "project-alpha"},
        )
        assert resp.status_code == 200
        assert any("DROP GRAPH" in c for c in fake.update_calls)
        assert any("DELETE" in c for c in fake.update_calls)

    def test_owning_repository_without_force_gets_409_on_dependant(self):
        fake = _ScenarioFakeFuseki()
        client = _client(fake)
        resp = client.delete(
            "/scenarios/sc_shared", headers={"X-CESDH-Repository": "project-alpha"}
        )
        assert resp.status_code == 409
        assert fake.update_calls == []

    def test_unlink_sparql_is_scoped_to_the_caller_repository(self):
        fake = _ScenarioFakeFuseki()
        client = _client(fake)
        client.delete(
            "/scenarios/sc_shared",
            params={"force": "true"},
            headers={"X-CESDH-Repository": "project-alpha"},
        )
        unlink_calls = [c for c in fake.update_calls if "DELETE" in c and "DROP" not in c]
        assert unlink_calls and 'energy:inRepository "project-alpha"' in unlink_calls[0]


# ---------------------------------------------------------------------------
# resolve_dataset / download_dataset / delete_dataset — cross-tenant lookups
# ---------------------------------------------------------------------------


_ALPHA_ROW = {
    "storedIn": "lakefs://project-alpha/main/raw/dataset_alpha1/model.yaml",
    "format": "yaml",
    "branch": "main",
    "validationStatus": "passed",
}


class _DatasetFakeFuseki:
    """dataset_alpha1 exists only under project-alpha's energy:inRepository stamp."""

    async def execute_query(self, sparql: str):
        if 'energy:inRepository "project-alpha"' in sparql:
            return _bindings([_ALPHA_ROW])
        return _bindings([])

    async def execute_update(self, sparql: str):
        raise AssertionError("execute_update must not be called for an unowned dataset")


class TestDatasetLookupMultiTenantIsolation:
    def test_resolve_dataset_cross_tenant_returns_404(self):
        client = _client(_DatasetFakeFuseki())
        resp = client.get(
            "/datasets/dataset_alpha1/resolve",
            headers={"X-CESDH-Repository": "project-beta"},
        )
        assert resp.status_code == 404

    def test_resolve_dataset_owning_repository_returns_200(self):
        client = _client(_DatasetFakeFuseki())
        resp = client.get(
            "/datasets/dataset_alpha1/resolve",
            headers={"X-CESDH-Repository": "project-alpha"},
        )
        assert resp.status_code == 200
        assert resp.json()["dataset_id"] == "dataset_alpha1"

    def test_download_dataset_cross_tenant_returns_404(self):
        client = _client(_DatasetFakeFuseki())
        resp = client.get(
            "/datasets/dataset_alpha1/download",
            headers={"X-CESDH-Repository": "project-beta"},
        )
        assert resp.status_code == 404

    def test_delete_dataset_cross_tenant_returns_404(self):
        client = _client(_DatasetFakeFuseki())
        resp = client.delete(
            "/datasets/dataset_alpha1",
            headers={"X-CESDH-Repository": "project-beta"},
        )
        assert resp.status_code == 404

    def test_delete_dataset_cross_tenant_never_touches_lakefs_or_fuseki_update(self):
        fake = _DatasetFakeFuseki()
        client = _client(fake)
        resp = client.delete(
            "/datasets/dataset_alpha1",
            headers={"X-CESDH-Repository": "project-beta"},
        )
        # _DatasetFakeFuseki.execute_update raises if ever called — reaching this
        # assertion at all proves delete never got past the (empty) resolve step.
        assert resp.status_code == 404
