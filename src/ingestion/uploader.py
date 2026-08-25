import logging

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config

from src.gateway.config import settings
from src.gateway.services.lakefs_client import (
    LakeFSError,
    commit,
    ensure_branch,
    ensure_repository,
)

logger = logging.getLogger(__name__)

_MB = 1024 * 1024

STORAGE_TIERS = ("raw", "transformed", "analytics")

_s3_client = None


def _get_s3():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client(
            "s3",
            endpoint_url=settings.lakefs_url,
            aws_access_key_id=settings.lakefs_access_key_id,
            aws_secret_access_key=settings.lakefs_secret_access_key,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
            ),
        )
    return _s3_client


def _build_key(branch: str, tier: str, dataset_id: str, filename: str) -> str:
    """Build a LakeFS object key: [branch]/[tier]/[dataset_id]/[filename]."""
    if tier not in STORAGE_TIERS:
        raise ValueError(
            f"Invalid storage tier '{tier}': must be one of {STORAGE_TIERS}"
        )
    return f"{branch}/{tier}/{dataset_id}/{filename}"


def setup(repo: str, branch: str = "main") -> None:
    ensure_repository(repo)
    ensure_branch(repo, branch)


def upload(
    repo: str,
    local_path: str,
    branch: str,
    dataset_id: str,
    filename: str,
    owner: str,
    fmt: str,
    ingested_at: str,
    commit_message: str = "",
) -> tuple[str, str]:
    """Upload file to LakeFS raw tier and commit. Returns (lakefs_uri, commit_sha).

    commit_message, when supplied, replaces the auto-generated
    "ingest: dataset=... owner=... format=..." subject line. The structured
    commit metadata (dataset_id, owner, format, ingested_at) is attached either
    way, so a custom message adds context without losing machine-readable
    provenance.
    """
    key = _build_key(branch, "raw", dataset_id, filename)
    transfer_cfg = TransferConfig(
        multipart_threshold=settings.multipart_threshold_mb * _MB,
        multipart_chunksize=settings.multipart_threshold_mb * _MB,
    )
    try:
        _get_s3().upload_file(
            local_path,
            repo,
            key,
            Config=transfer_cfg,
        )
        logger.info(
            "Uploaded %s to LakeFS repo=%s key=%s",
            filename,
            repo,
            key,
        )
    except Exception as exc:
        raise LakeFSError(f"S3 upload failed: {exc}") from exc

    try:
        commit_sha = commit(
            repo, branch, dataset_id, owner, fmt, ingested_at, message=commit_message
        )
    except LakeFSError as exc:
        raise LakeFSError(
            f"S3 upload succeeded but LakeFS commit failed (object staged, not committed): {exc}"
        ) from exc
    lakefs_uri = f"lakefs://{repo}/{key}"
    return lakefs_uri, commit_sha


def upload_artifact(
    repo: str,
    local_path: str,
    branch: str,
    tier: str,
    dataset_id: str,
    filename: str,
) -> str:
    """Upload a derived artifact (transformed TTL, analytics output) and commit. Returns lakefs_uri."""
    if tier == "raw":
        raise ValueError("Use upload() for the raw tier")
    key = _build_key(branch, tier, dataset_id, filename)
    transfer_cfg = TransferConfig(
        multipart_threshold=settings.multipart_threshold_mb * _MB,
        multipart_chunksize=settings.multipart_threshold_mb * _MB,
    )
    try:
        _get_s3().upload_file(
            local_path, repo, key, Config=transfer_cfg
        )
        logger.info("Artifact uploaded: repo=%s key=%s", repo, key)
    except Exception as exc:
        raise LakeFSError(f"S3 artifact upload failed: {exc}") from exc

    try:
        commit(
            repo,
            branch,
            dataset_id,
            owner="platform",
            fmt=tier,
            ingested_at="",
            message=f"artifact: {tier}/{dataset_id}/{filename}",
        )
    except LakeFSError as exc:
        raise LakeFSError(
            f"Artifact S3 upload succeeded but LakeFS commit failed (object staged, not committed): {exc}"
        ) from exc
    return f"lakefs://{repo}/{key}"
