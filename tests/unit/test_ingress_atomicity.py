"""End-to-end atomicity coverage for POST /ingress/upload.

Prior coverage (tests/unit/test_multi_repo.py::TestLakeFSRollback) only unit-tests
rollback_upload() in isolation with _api() mocked directly. It never drove the
actual FastAPI upload endpoint, so a bug in the object-path derivation or call
wiring inside routers/ingress.py's Fuseki-failure handler would not have been
caught. These tests call upload_dataset() itself with a mocked Fuseki failure on
the catalog write (the step immediately after a successful LakeFS upload) and
assert rollback_upload() is invoked with the correct (repo, branch, object_path,
dataset_id).
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


def _fake_validation_result():
    return SimpleNamespace(
        model=None,
        hard_errors=[],
        warnings=[],
        entity_counts={},
        format_detected="csv",
        checksum="sha256:testchecksum",
        file_size_bytes=42,
        scenario_type="baseline",
        reference_scenario_id=None,
        ingestion_tier=1,
    )


class _FakeFuseki:
    """execute_query always returns no rows (no conflicts, no branch scenario);
    execute_update always fails, simulating a Fuseki outage right after the
    LakeFS upload has already succeeded."""

    async def execute_query(self, sparql):
        return {"results": {"bindings": []}}

    async def execute_update(self, sparql):
        from src.gateway.services.fuseki_client import FusekiError
        raise FusekiError("simulated Fuseki outage during catalog write")


def _upload_test_client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.gateway.dependencies import fuseki_dep, registry_dep
    from src.gateway.routers import ingress as ingress_router

    app = FastAPI()
    app.include_router(ingress_router.router)
    app.dependency_overrides[fuseki_dep] = lambda: _FakeFuseki()
    app.dependency_overrides[registry_dep] = lambda: MagicMock()
    return TestClient(app)


def _fake_upload(repo, tmp_path, branch, dataset_id, filename, owner, fmt, ingested_at):
    return f"lakefs://{repo}/{branch}/raw/{dataset_id}/{filename}", "commit123abc"


class TestUploadRollbackOnFusekiFailure:
    def test_fuseki_catalog_write_failure_triggers_lakefs_rollback(self):
        client = _upload_test_client()

        with patch(
            "src.gateway.routers.ingress.validator.validate",
            return_value=_fake_validation_result(),
        ), patch(
            "src.gateway.routers.ingress.uploader.setup", return_value=None
        ), patch(
            "src.gateway.routers.ingress.uploader.upload", side_effect=_fake_upload
        ), patch(
            "src.gateway.routers.ingress.rollback_upload"
        ) as mock_rollback:
            resp = client.post(
                "/ingress/upload",
                headers={"X-CESDH-Repository": "test-repo"},
                data={"owner": "tester", "branch": "main", "allow_direct_main": "true"},
                files={"file": ("upload.csv", b"a,b\n1,2\n", "text/csv")},
            )

        assert resp.status_code == 500
        assert "rolled back" in resp.json()["detail"]

        mock_rollback.assert_called_once()
        called_repo, called_branch, called_path, called_dataset_id = mock_rollback.call_args.args
        assert called_repo == "test-repo"
        assert called_branch == "main"
        assert called_path == f"raw/{called_dataset_id}/upload.csv"
        assert called_dataset_id.startswith("dataset_")

    def test_rollback_failure_is_swallowed_but_still_returns_500(self):
        client = _upload_test_client()
        from src.gateway.services.lakefs_client import LakeFSError

        with patch(
            "src.gateway.routers.ingress.validator.validate",
            return_value=_fake_validation_result(),
        ), patch(
            "src.gateway.routers.ingress.uploader.setup", return_value=None
        ), patch(
            "src.gateway.routers.ingress.uploader.upload", side_effect=_fake_upload
        ), patch(
            "src.gateway.routers.ingress.rollback_upload",
            side_effect=LakeFSError("LakeFS also unreachable"),
        ) as mock_rollback:
            resp = client.post(
                "/ingress/upload",
                headers={"X-CESDH-Repository": "test-repo"},
                data={"owner": "tester", "branch": "main", "allow_direct_main": "true"},
                files={"file": ("upload.csv", b"a,b\n1,2\n", "text/csv")},
            )

        assert resp.status_code == 500
        mock_rollback.assert_called_once()
