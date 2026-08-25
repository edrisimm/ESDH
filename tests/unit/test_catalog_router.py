"""Tests for the multi-repository catalog aggregate endpoint and repository
discovery endpoint (src/gateway/routers/catalog.py, src/gateway/routers/repositories.py).

Covers the "All Repositories" catalog filter: GET /catalog/datasets/all must
merge datasets across every provisioned repository while still issuing one
individually repository-scoped SPARQL query per repository (never a single
unscoped, cross-tenant query) — the same guarantee enforced by
inject_repo_filter() for every other endpoint.
"""

from __future__ import annotations

from typing import Any, Dict, List


def _bindings(rows: List[dict]) -> Dict[str, Any]:
    return {"results": {"bindings": [{k: {"value": v} for k, v in row.items()} for row in rows]}}


class _MultiRepoFakeFuseki:
    """Simulates a catalog graph holding one active dataset per repository."""

    def __init__(self, repo_rows: Dict[str, dict]):
        self.repo_rows = repo_rows
        self.queries: List[str] = []

    async def execute_query(self, sparql: str):
        self.queries.append(sparql)
        if "?cls" in sparql:
            # entity-class lookup — no classes needed for these tests
            return _bindings([])
        for repo, row in self.repo_rows.items():
            if f'energy:inRepository "{repo}"' in sparql:
                return _bindings([row])
        return _bindings([])


def _catalog_client(fake_fuseki):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.gateway.dependencies import fuseki_dep
    from src.gateway.routers import catalog as catalog_router

    app = FastAPI()
    app.include_router(catalog_router.router, prefix="/catalog")
    app.dependency_overrides[fuseki_dep] = lambda: fake_fuseki
    return TestClient(app), catalog_router


def _repo_client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.gateway.routers import repositories as repositories_router

    app = FastAPI()
    app.include_router(repositories_router.router)
    return TestClient(app), repositories_router


_ALPHA_ROW = {
    "dataset": "http://energy.ethz.ch/schema#dataset_alpha1",
    "dataset_id": "dataset_alpha1",
    "title": "Alpha Grid Model",
    "format": "yaml",
    "branch": "main",
    "owner": "http://energy.ethz.ch/schema#agent_alice",
    "issued": "2026-07-01T10:00:00Z",
    "validation_status": "passed",
}

_BETA_ROW = {
    "dataset": "http://energy.ethz.ch/schema#dataset_beta1",
    "dataset_id": "dataset_beta1",
    "title": "Beta Grid Model",
    "format": "csv",
    "branch": "main",
    "owner": "http://energy.ethz.ch/schema#agent_bob",
    "issued": "2026-07-02T10:00:00Z",
    "validation_status": "passed",
}


class TestDatasetsAllAggregateEndpoint:
    def test_returns_datasets_from_every_repository(self, monkeypatch):
        fake = _MultiRepoFakeFuseki({"project-alpha": _ALPHA_ROW, "project-beta": _BETA_ROW})
        client, catalog_router = _catalog_client(fake)
        monkeypatch.setattr(
            catalog_router, "list_repositories", lambda: ["project-alpha", "project-beta"]
        )

        resp = client.get("/catalog/datasets/all")

        assert resp.status_code == 200
        body = resp.json()
        dataset_ids = {row["dataset_id"] for row in body}
        assert dataset_ids == {"dataset_alpha1", "dataset_beta1"}

    def test_each_dataset_stamped_with_its_source_repository(self, monkeypatch):
        fake = _MultiRepoFakeFuseki({"project-alpha": _ALPHA_ROW, "project-beta": _BETA_ROW})
        client, catalog_router = _catalog_client(fake)
        monkeypatch.setattr(
            catalog_router, "list_repositories", lambda: ["project-alpha", "project-beta"]
        )

        resp = client.get("/catalog/datasets/all")

        by_id = {row["dataset_id"]: row for row in resp.json()}
        assert by_id["dataset_alpha1"]["repository"] == "project-alpha"
        assert by_id["dataset_beta1"]["repository"] == "project-beta"

    def test_every_query_is_individually_repository_scoped(self, monkeypatch):
        """The aggregate must never issue a query lacking a per-repository
        energy:inRepository restriction — it fans out scoped queries rather
        than relaxing inject_repo_filter."""
        fake = _MultiRepoFakeFuseki({"project-alpha": _ALPHA_ROW, "project-beta": _BETA_ROW})
        client, catalog_router = _catalog_client(fake)
        monkeypatch.setattr(
            catalog_router, "list_repositories", lambda: ["project-alpha", "project-beta"]
        )

        client.get("/catalog/datasets/all")

        main_queries = [q for q in fake.queries if "?cls" not in q]
        assert main_queries
        for q in main_queries:
            assert (
                'energy:inRepository "project-alpha"' in q
                or 'energy:inRepository "project-beta"' in q
            )

    def test_no_repository_header_required(self, monkeypatch):
        fake = _MultiRepoFakeFuseki({"project-alpha": _ALPHA_ROW})
        client, catalog_router = _catalog_client(fake)
        monkeypatch.setattr(catalog_router, "list_repositories", lambda: ["project-alpha"])

        resp = client.get("/catalog/datasets/all")

        assert resp.status_code == 200

    def test_empty_repository_list_returns_empty_result(self, monkeypatch):
        fake = _MultiRepoFakeFuseki({})
        client, catalog_router = _catalog_client(fake)
        monkeypatch.setattr(catalog_router, "list_repositories", lambda: [])

        resp = client.get("/catalog/datasets/all")

        assert resp.status_code == 200
        assert resp.json() == []

    def test_lakefs_error_surfaces_as_503(self, monkeypatch):
        from src.gateway.services.lakefs_client import LakeFSError

        fake = _MultiRepoFakeFuseki({})
        client, catalog_router = _catalog_client(fake)

        def _raise():
            raise LakeFSError("lakefs down")

        monkeypatch.setattr(catalog_router, "list_repositories", _raise)

        resp = client.get("/catalog/datasets/all")

        assert resp.status_code == 503

    def test_single_repository_endpoint_still_requires_header(self):
        fake = _MultiRepoFakeFuseki({"project-alpha": _ALPHA_ROW})
        client, _ = _catalog_client(fake)

        resp = client.get("/catalog/datasets")

        assert resp.status_code == 422

    def test_single_repository_endpoint_stamps_repository_field(self):
        fake = _MultiRepoFakeFuseki({"project-alpha": _ALPHA_ROW})
        client, _ = _catalog_client(fake)

        resp = client.get(
            "/catalog/datasets", headers={"X-CESDH-Repository": "project-alpha"}
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["repository"] == "project-alpha"


class TestRepositoriesDiscoveryEndpoint:
    def test_lists_provisioned_repositories(self, monkeypatch):
        client, repositories_router = _repo_client()
        monkeypatch.setattr(
            repositories_router, "list_repositories", lambda: ["project-alpha", "project-beta"]
        )

        resp = client.get("/repositories")

        assert resp.status_code == 200
        assert resp.json() == ["project-alpha", "project-beta"]

    def test_no_repository_header_required(self, monkeypatch):
        client, repositories_router = _repo_client()
        monkeypatch.setattr(repositories_router, "list_repositories", lambda: [])

        resp = client.get("/repositories")

        assert resp.status_code == 200

    def test_lakefs_error_surfaces_as_503(self, monkeypatch):
        from src.gateway.services.lakefs_client import LakeFSError

        client, repositories_router = _repo_client()

        def _raise():
            raise LakeFSError("lakefs down")

        monkeypatch.setattr(repositories_router, "list_repositories", _raise)

        resp = client.get("/repositories")

        assert resp.status_code == 503
