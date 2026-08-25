"""Unit tests for the multi-repository architecture:
  - Repository-aware URI generation and energy:inRepository predicate
  - Dynamic, per-project LakeFS repository + MinIO bucket provisioning
  - LakeFS rollback integrity on Fuseki failure
  - SDK repository is mandatory (no legacy/backward-compat defaults)
  - Gateway-level multi-tenant query isolation
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError


# ---------------------------------------------------------------------------
# Repository-aware URI generation
# ---------------------------------------------------------------------------

class TestRepoAwareURI:
    def test_build_repo_aware_uri(self):
        from src.gateway.services.rdf_builder import build_repo_aware_uri
        uri = build_repo_aware_uri("project-alpha", "dataset_abc123")
        assert uri == "http://energy.ethz.ch/resource/repository/project-alpha/dataset/dataset_abc123"

    def test_build_inrepository_filter(self):
        from src.gateway.services.rdf_builder import build_inrepository_filter
        flt = build_inrepository_filter("project-alpha")
        assert "energy:inRepository" in flt
        assert "project-alpha" in flt

    def test_build_dataset_sparql_stamps_inrepository(self):
        from src.gateway.services.rdf_builder import build_dataset_sparql
        sparql = build_dataset_sparql(
            dataset_id="dataset_abc123",
            filename="test.yaml",
            owner="alice",
            version="1.0",
            branch="main",
            description="test",
            lakefs_uri="lakefs://project-alpha/main/raw/dataset_abc123/test.yaml",
            commit_sha="abc",
            fmt="yaml",
            file_size=1024,
            checksum="sha256:xxx",
            validation_status="passed",
            validation_warning_count=0,
            entity_counts={},
            ingested_at="2026-01-01T00:00:00Z",
            repository="project-alpha",
        )
        assert 'energy:inRepository "project-alpha"' in sparql
        assert "owl:sameAs" in sparql
        assert (
            "http://energy.ethz.ch/resource/repository/project-alpha/dataset/dataset_abc123"
            in sparql
        )

    def test_indexer_repo_dataset_graph_uri(self):
        from src.knowledge_graph.indexer import repo_dataset_graph_uri
        uri = repo_dataset_graph_uri("project-alpha", "dataset_abc123")
        assert "project-alpha" in uri
        assert "dataset_abc123" in uri

    def test_inject_repo_filter_scopes_catalog_graph_block(self):
        from src.knowledge_graph.indexer import inject_repo_filter
        from src.gateway.services.rdf_builder import GRAPH_CATALOG
        body = f"SELECT ?dataset WHERE {{ GRAPH <{GRAPH_CATALOG}> {{ ?dataset a dcat:Dataset . }} }}"
        scoped = inject_repo_filter(body, "project-alpha")
        assert 'energy:inRepository "project-alpha"' in scoped


# ---------------------------------------------------------------------------
# Dynamic per-project LakeFS repository + MinIO bucket provisioning
# ---------------------------------------------------------------------------

class TestMinIOBucketAutoprovision:
    def test_creates_bucket_when_missing(self):
        with patch("boto3.client") as mock_boto:
            mock_s3 = MagicMock()
            mock_boto.return_value = mock_s3
            mock_s3.head_bucket.side_effect = ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket"
            )
            from src.gateway.services.lakefs_client import _ensure_minio_bucket
            _ensure_minio_bucket("project-alpha")
            mock_s3.create_bucket.assert_called_once_with(Bucket="project-alpha-bucket")

    def test_skips_creation_when_bucket_exists(self):
        with patch("boto3.client") as mock_boto:
            mock_s3 = MagicMock()
            mock_boto.return_value = mock_s3
            mock_s3.head_bucket.return_value = {}
            from src.gateway.services.lakefs_client import _ensure_minio_bucket
            _ensure_minio_bucket("project-alpha")
            mock_s3.create_bucket.assert_not_called()

    def test_bucket_name_convention_uses_dash_bucket_suffix(self):
        with patch("boto3.client") as mock_boto:
            mock_s3 = MagicMock()
            mock_boto.return_value = mock_s3
            mock_s3.head_bucket.return_value = {}
            from src.gateway.services.lakefs_client import _ensure_minio_bucket
            _ensure_minio_bucket("my-project")
            mock_s3.head_bucket.assert_called_once_with(Bucket="my-project-bucket")

    def test_project_beta_gets_own_bucket(self):
        with patch("boto3.client") as mock_boto:
            mock_s3 = MagicMock()
            mock_boto.return_value = mock_s3
            mock_s3.head_bucket.side_effect = ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket"
            )
            from src.gateway.services.lakefs_client import _ensure_minio_bucket
            _ensure_minio_bucket("project-beta")
            mock_s3.create_bucket.assert_called_once_with(Bucket="project-beta-bucket")


class TestDynamicRepositoryProvisioning:
    """ensure_repository() is called per-project (not once at startup) — there is
    no platform-wide default LakeFS repository. Each project gets its own LakeFS
    repository backed by its own dedicated MinIO bucket."""

    def test_ensure_repository_creates_project_alpha_with_isolated_namespace(self):
        with patch("src.gateway.services.lakefs_client._ensure_minio_bucket") as mock_bucket, \
             patch("src.gateway.services.lakefs_client._api") as mock_api:
            mock_api.side_effect = [MagicMock(status_code=404), MagicMock(status_code=201)]
            from src.gateway.services.lakefs_client import ensure_repository
            ensure_repository("project-alpha")

        mock_bucket.assert_called_once_with("project-alpha")
        create_call = mock_api.call_args_list[1]
        assert create_call.args[0] == "POST"
        assert create_call.kwargs["json"]["name"] == "project-alpha"
        assert create_call.kwargs["json"]["storage_namespace"] == "s3://project-alpha-bucket"

    def test_ensure_repository_project_beta_gets_distinct_namespace(self):
        with patch("src.gateway.services.lakefs_client._ensure_minio_bucket") as mock_bucket, \
             patch("src.gateway.services.lakefs_client._api") as mock_api:
            mock_api.side_effect = [MagicMock(status_code=404), MagicMock(status_code=201)]
            from src.gateway.services.lakefs_client import ensure_repository
            ensure_repository("project-beta")

        mock_bucket.assert_called_once_with("project-beta")
        create_call = mock_api.call_args_list[1]
        assert create_call.kwargs["json"]["storage_namespace"] == "s3://project-beta-bucket"

    def test_ensure_repository_skips_creation_when_already_exists(self):
        with patch("src.gateway.services.lakefs_client._ensure_minio_bucket"), \
             patch("src.gateway.services.lakefs_client._api") as mock_api:
            mock_api.return_value = MagicMock(status_code=200)
            from src.gateway.services.lakefs_client import ensure_repository
            ensure_repository("project-alpha")
        assert mock_api.call_count == 1

    def test_lakefs_object_calls_are_scoped_to_the_project_repo_path(self):
        with patch("src.gateway.services.lakefs_client._api") as mock_api:
            mock_api.return_value = MagicMock(status_code=204)
            from src.gateway.services.lakefs_client import delete_object
            delete_object("project-alpha", "main", "raw/dataset_x/f.yaml")
        path_arg = mock_api.call_args.args[1]
        assert "/repositories/project-alpha/" in path_arg
        assert "/repositories/project-beta/" not in path_arg


# ---------------------------------------------------------------------------
# LakeFS rollback integrity
# ---------------------------------------------------------------------------

class TestLakeFSRollback:
    def test_rollback_calls_delete_then_commit_on_the_correct_repo(self):
        with patch("src.gateway.services.lakefs_client._api") as mock_api:
            delete_resp = MagicMock()
            delete_resp.status_code = 204
            commit_resp = MagicMock()
            commit_resp.status_code = 201
            commit_resp.json.return_value = {"id": "rollback-sha"}
            mock_api.side_effect = [delete_resp, commit_resp]

            from src.gateway.services.lakefs_client import rollback_upload
            rollback_upload("project-alpha", "main", "raw/dataset_abc123/test.yaml", "dataset_abc123")

            assert mock_api.call_count == 2
            first_call = mock_api.call_args_list[0]
            assert first_call.args[0] == "DELETE"
            assert "/repositories/project-alpha/" in first_call.args[1]

    def test_rollback_wraps_errors_as_lakefs_error(self):
        with patch("src.gateway.services.lakefs_client._api") as mock_api:
            mock_api.side_effect = Exception("network failure")
            from src.gateway.services.lakefs_client import LakeFSError, rollback_upload
            with pytest.raises(LakeFSError, match="Rollback failed"):
                rollback_upload("project-alpha", "main", "raw/dataset_x/file.yaml", "dataset_x")


# ---------------------------------------------------------------------------
# SDK — repository is mandatory, no legacy/backward-compat defaults
# ---------------------------------------------------------------------------

class TestSDKRepositoryRequired:
    def test_client_requires_repository_argument(self):
        from src.sdk.client import EnergyDLMClient
        with pytest.raises(TypeError):
            EnergyDLMClient(gateway_url="http://localhost:8080")

    def test_client_rejects_blank_repository(self):
        from src.sdk.client import EnergyDLMClient
        with pytest.raises(ValueError):
            EnergyDLMClient(gateway_url="http://localhost:8080", repository="   ")

    def test_repo_headers_always_set(self):
        from src.sdk.client import EnergyDLMClient
        client = EnergyDLMClient(gateway_url="http://localhost:8080", repository="project-alpha")
        assert client._repo_headers() == {"X-CESDH-Repository": "project-alpha"}

    def test_alpha_and_beta_clients_have_distinct_headers(self):
        from src.sdk.client import EnergyDLMClient
        alpha = EnergyDLMClient(gateway_url="http://localhost:8080", repository="project-alpha")
        beta = EnergyDLMClient(gateway_url="http://localhost:8080", repository="project-beta")
        assert alpha._repo_headers() != beta._repo_headers()
        assert alpha._repo_headers()["X-CESDH-Repository"] == "project-alpha"
        assert beta._repo_headers()["X-CESDH-Repository"] == "project-beta"

    def test_functional_api_requires_repository_argument(self):
        import src.sdk as cesdh
        with pytest.raises(TypeError):
            cesdh.search("2030 offshore wind scenarios")

    def test_functional_api_rejects_blank_repository(self):
        import src.sdk as cesdh
        with pytest.raises(ValueError):
            cesdh.search("2030 offshore wind scenarios", repository="   ")

    def test_functional_api_caches_client_per_repository(self):
        import src.sdk as cesdh
        c1 = cesdh._client_for("project-alpha")
        c2 = cesdh._client_for("project-alpha")
        c3 = cesdh._client_for("project-beta")
        assert c1 is c2
        assert c1 is not c3
        assert c3.repository == "project-beta"


# ---------------------------------------------------------------------------
# Gateway — multi-tenant query isolation
# ---------------------------------------------------------------------------

class _FakeFuseki:
    """Captures the exact SPARQL text the router sends, without a live Fuseki."""

    def __init__(self):
        self.last_query = None

    async def execute_query(self, sparql):
        self.last_query = sparql
        return {"results": {"bindings": []}}


def _catalog_test_client(fake_fuseki):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.gateway.dependencies import fuseki_dep
    from src.gateway.routers import catalog as catalog_router

    app = FastAPI()
    app.include_router(catalog_router.router, prefix="/catalog")
    app.dependency_overrides[fuseki_dep] = lambda: fake_fuseki
    return TestClient(app)


class TestInjectRepoFilterHardening:
    """Regression coverage for the confirmed cross-tenant /search/sparql leak:
    inject_repo_filter() must scope EVERY GRAPH block (not just the first), must
    reject queries it cannot scope at all, and must correctly find the closing
    brace of a GRAPH block even when it contains nested OPTIONAL blocks."""

    def test_rejects_query_with_no_graph_clause(self):
        from src.knowledge_graph.indexer import UnscopableQueryError, inject_repo_filter
        with pytest.raises(UnscopableQueryError):
            inject_repo_filter("SELECT * WHERE { ?s ?p ?o }", "project-alpha")

    def test_scopes_every_catalog_graph_occurrence_not_just_first(self):
        from src.gateway.services.rdf_builder import GRAPH_CATALOG
        from src.knowledge_graph.indexer import inject_repo_filter
        body = (
            f"SELECT * WHERE {{ "
            f"{{ GRAPH <{GRAPH_CATALOG}> {{ ?a a <X> . }} }} UNION "
            f"{{ GRAPH <{GRAPH_CATALOG}> {{ ?b a <Y> . }} }} }}"
        )
        scoped = inject_repo_filter(body, "project-alpha")
        assert scoped.count('?dataset energy:inRepository "project-alpha"') == 2

    def test_scopes_literal_non_catalog_graph_via_self_reference(self):
        from src.knowledge_graph.indexer import inject_repo_filter
        body = "SELECT * WHERE { GRAPH <http://energy.ethz.ch/graph/dataset/dataset_x> { ?s ?p ?o } }"
        scoped = inject_repo_filter(body, "project-alpha")
        assert (
            '<http://energy.ethz.ch/graph/dataset/dataset_x> energy:inRepository "project-alpha" .'
            in scoped
        )

    def test_scopes_variable_graph_via_self_reference(self):
        from src.knowledge_graph.indexer import inject_repo_filter
        body = "SELECT * WHERE { GRAPH ?sg { ?sc energy:geographicRegion ?region . } }"
        scoped = inject_repo_filter(body, "project-alpha")
        assert '?sg energy:inRepository "project-alpha" .' in scoped

    def test_injected_filter_lands_at_top_level_not_inside_nested_optional(self):
        from src.gateway.services.rdf_builder import GRAPH_CATALOG
        from src.knowledge_graph.indexer import inject_repo_filter
        body = (
            f"SELECT * WHERE {{ GRAPH <{GRAPH_CATALOG}> {{ "
            f"?d a <X> . OPTIONAL {{ ?d <Y> ?z . }} }} }}"
        )
        scoped = inject_repo_filter(body, "project-alpha")
        optional_idx = scoped.index("OPTIONAL")
        filter_idx = scoped.index('?dataset energy:inRepository "project-alpha"')
        assert filter_idx > optional_idx

    def test_content_graph_is_only_readable_by_the_repository_that_stamped_it(self):
        # Regression for the confirmed leak: GET /models/... content and raw
        # GRAPH <dataset/...> passthrough reads must not cross repositories.
        from src.ingestion.cesdm_yaml_to_ttl import build_shred_sparql
        sparql, _ = build_shred_sparql(
            {"nodes": {}},
            "dataset_x",
            metadata_graph_uri="http://energy.ethz.ch/graph/catalog",
            repository="project-alpha",
        )
        assert (
            '<http://energy.ethz.ch/graph/dataset/dataset_x> '
            '<http://energy.ethz.ch/schema#inRepository> "project-alpha"' in sparql
        )


class TestModelRegistryNamespacing:
    def test_get_is_scoped_by_repository(self):
        from src.gateway.services.cesdm_store import ModelRegistry
        registry = ModelRegistry(max_size=10)
        model = object()
        registry.store("project-alpha", "dataset_shared", model)
        assert registry.get("project-alpha", "dataset_shared") is model
        assert registry.get("project-beta", "dataset_shared") is None

    def test_lock_is_scoped_by_repository(self):
        from src.gateway.services.cesdm_store import ModelRegistry
        registry = ModelRegistry(max_size=10)
        registry.store("project-alpha", "dataset_shared", object())
        assert registry.lock("project-alpha", "dataset_shared") is not registry.lock(
            "project-beta", "dataset_shared"
        )


class _DummyModel:
    def __init__(self):
        self.entities = {}
        self.classes = {}


def _entities_test_client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.gateway.dependencies import registry_dep
    from src.gateway.routers import entities as entities_router
    from src.gateway.services.cesdm_store import ModelRegistry

    app = FastAPI()
    app.include_router(entities_router.router, prefix="/models")
    registry = ModelRegistry(max_size=10)
    registry.store("project-alpha", "dataset_shared123", _DummyModel())
    app.dependency_overrides[registry_dep] = lambda: registry
    return TestClient(app)


class TestEntitiesRouterMultiTenantIsolation:
    """Regression coverage for the confirmed leak: /models/* previously had no
    repository dependency at all and read a single global registry keyed only
    by dataset_id."""

    def test_missing_repository_header_is_rejected(self):
        client = _entities_test_client()
        resp = client.get("/models/dataset_shared123/entities")
        assert resp.status_code == 422

    def test_owning_repository_can_read_its_dataset(self):
        client = _entities_test_client()
        resp = client.get(
            "/models/dataset_shared123/entities",
            headers={"X-CESDH-Repository": "project-alpha"},
        )
        assert resp.status_code == 200

    def test_other_repository_gets_404_not_the_data(self):
        client = _entities_test_client()
        resp = client.get(
            "/models/dataset_shared123/entities",
            headers={"X-CESDH-Repository": "project-beta"},
        )
        assert resp.status_code == 404


class TestSDKEntityMethodsSendRepositoryHeader:
    """Regression coverage: get_entity/list_entities/get_schema used to accept
    `repository` only to select a cached client, then drop it before the HTTP
    call — the header was never actually sent."""

    def _client(self):
        from src.sdk.client import EnergyDLMClient
        return EnergyDLMClient(gateway_url="http://localhost:8080", repository="project-alpha")

    def test_get_entity_sends_repo_header(self):
        with patch("requests.get") as mock_get:
            mock_get.return_value = MagicMock(json=lambda: {})
            self._client().get_entity("dataset_x", "entity_y")
            assert mock_get.call_args.kwargs["headers"] == {"X-CESDH-Repository": "project-alpha"}

    def test_list_entities_sends_repo_header(self):
        with patch("requests.get") as mock_get:
            mock_get.return_value = MagicMock(json=lambda: [])
            self._client().list_entities("dataset_x")
            assert mock_get.call_args.kwargs["headers"] == {"X-CESDH-Repository": "project-alpha"}

    def test_get_schema_sends_repo_header(self):
        with patch("requests.get") as mock_get:
            mock_get.return_value = MagicMock(json=lambda: [])
            self._client().get_schema("dataset_x")
            assert mock_get.call_args.kwargs["headers"] == {"X-CESDH-Repository": "project-alpha"}


class TestBucketCreateRaceConditionHandling:
    def test_bucket_already_owned_by_you_is_treated_as_success(self):
        with patch("boto3.client") as mock_boto:
            mock_s3 = MagicMock()
            mock_boto.return_value = mock_s3
            mock_s3.head_bucket.side_effect = ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket"
            )
            mock_s3.create_bucket.side_effect = ClientError(
                {"Error": {"Code": "BucketAlreadyOwnedByYou", "Message": "owned"}}, "CreateBucket"
            )
            from src.gateway.services.lakefs_client import _ensure_minio_bucket
            _ensure_minio_bucket("project-alpha")  # must not raise

    def test_bucket_already_exists_is_treated_as_success(self):
        with patch("boto3.client") as mock_boto:
            mock_s3 = MagicMock()
            mock_boto.return_value = mock_s3
            mock_s3.head_bucket.side_effect = ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket"
            )
            mock_s3.create_bucket.side_effect = ClientError(
                {"Error": {"Code": "BucketAlreadyExists", "Message": "exists"}}, "CreateBucket"
            )
            from src.gateway.services.lakefs_client import _ensure_minio_bucket
            _ensure_minio_bucket("project-alpha")  # must not raise

    def test_other_create_bucket_error_still_raises(self):
        with patch("boto3.client") as mock_boto:
            mock_s3 = MagicMock()
            mock_boto.return_value = mock_s3
            mock_s3.head_bucket.side_effect = ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket"
            )
            mock_s3.create_bucket.side_effect = ClientError(
                {"Error": {"Code": "500", "Message": "boom"}}, "CreateBucket"
            )
            from src.gateway.services.lakefs_client import LakeFSError, _ensure_minio_bucket
            with pytest.raises(LakeFSError):
                _ensure_minio_bucket("project-alpha")


class TestRepositoryCreateRaceConditionHandling:
    def test_409_on_create_is_treated_as_success(self):
        with patch("src.gateway.services.lakefs_client._ensure_minio_bucket"), \
             patch("src.gateway.services.lakefs_client._api") as mock_api:
            mock_api.side_effect = [MagicMock(status_code=404), MagicMock(status_code=409)]
            from src.gateway.services.lakefs_client import ensure_repository
            ensure_repository("project-alpha")  # must not raise


class TestCatalogMultiTenantIsolation:
    def test_missing_repository_header_is_rejected(self):
        client = _catalog_test_client(_FakeFuseki())
        resp = client.get("/catalog/datasets")
        assert resp.status_code == 422

    def test_invalid_repository_name_is_rejected(self):
        client = _catalog_test_client(_FakeFuseki())
        resp = client.get("/catalog/datasets", headers={"X-CESDH-Repository": "Not Valid!"})
        assert resp.status_code == 422

    def test_project_alpha_header_scopes_the_query_to_project_alpha(self):
        fake = _FakeFuseki()
        client = _catalog_test_client(fake)
        resp = client.get("/catalog/datasets", headers={"X-CESDH-Repository": "project-alpha"})
        assert resp.status_code == 200
        assert 'energy:inRepository "project-alpha"' in fake.last_query

    def test_project_beta_header_never_leaks_project_alpha_scoping(self):
        fake = _FakeFuseki()
        client = _catalog_test_client(fake)
        client.get("/catalog/datasets", headers={"X-CESDH-Repository": "project-beta"})
        assert 'energy:inRepository "project-beta"' in fake.last_query
        assert "project-alpha" not in fake.last_query

    def test_branches_endpoint_also_requires_repository(self):
        client = _catalog_test_client(_FakeFuseki())
        resp = client.get("/catalog/branches")
        assert resp.status_code == 422

    def test_entity_classes_endpoint_scopes_by_repository(self):
        fake = _FakeFuseki()
        client = _catalog_test_client(fake)
        client.get("/catalog/entity-classes", headers={"X-CESDH-Repository": "project-beta"})
        assert 'energy:inRepository "project-beta"' in fake.last_query
