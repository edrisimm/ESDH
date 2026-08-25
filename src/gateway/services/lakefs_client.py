import logging
import re
import time
from typing import List

import requests
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from src.gateway.config import settings

logger = logging.getLogger(__name__)

LAKEFS_API = f"{settings.lakefs_url}/api/v1"
_AUTH = (settings.lakefs_access_key_id, settings.lakefs_secret_access_key)


class LakeFSError(Exception):
    """LakeFS could not complete the call — transport failure or server error."""


class LakeFSValidationError(LakeFSError):
    """LakeFS rejected the *request* as malformed (HTTP 4xx).

    Separated from LakeFSError so routers can answer 400 instead of 503: a
    branch id containing a slash is the caller's mistake, and reporting it as
    "LakeFS unavailable" sends people to check container health for what is
    really a one-character input error.
    """


# LakeFS branch/tag id rule, quoted from its own validator:
#   "must consist of letters, digits, underscores and dashes, and cannot start
#    with a dash".  Slashes are NOT permitted — "scenario/CH_2040" is invalid.
_REF_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")


def validate_ref_name(name: str, kind: str = "branch") -> str:
    """Return `name` if LakeFS will accept it as a branch/tag id, else raise.

    Checked client-side before any HTTP call so the caller gets a precise
    message naming the offending characters rather than a generic 4xx relayed
    from LakeFS.
    """
    if not name or not name.strip():
        raise LakeFSValidationError(f"{kind} name must be a non-empty string")
    if not _REF_NAME_RE.match(name):
        raise LakeFSValidationError(
            f"invalid {kind} name {name!r}: LakeFS allows only letters, digits, "
            f"underscores and dashes, and it cannot start with a dash "
            f"(use 'scenario_CH_2040', not 'scenario/CH_2040')"
        )
    return name


def _api(method: str, path: str, **kwargs) -> requests.Response:
    url = f"{LAKEFS_API}{path}"
    try:
        resp = requests.request(method, url, auth=_AUTH, timeout=30, **kwargs)
    except requests.RequestException as exc:
        raise LakeFSError(f"LakeFS network error [{method} {path}]: {exc}") from exc
    return resp


def _ensure_minio_bucket(repo_name: str) -> None:
    """Autoprovision the dedicated MinIO bucket for repo_name if it does not exist.

    Bucket naming convention: {repo_name}-bucket.
    Uses the MinIO-compatible S3 API via boto3. Idempotent — no-op when the
    bucket already exists.
    """
    bucket_name = f"{repo_name}-bucket"
    try:
        s3 = boto3.client(
            "s3",
            endpoint_url=settings.minio_url,
            aws_access_key_id=settings.minio_access_key,
            aws_secret_access_key=settings.minio_secret_key,
            region_name="us-east-1",
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        try:
            s3.head_bucket(Bucket=bucket_name)
            logger.debug("MinIO bucket '%s' already exists", bucket_name)
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code in ("404", "NoSuchBucket", "403"):
                try:
                    s3.create_bucket(Bucket=bucket_name)
                    logger.info("Autoprovisioned MinIO bucket '%s' for repository '%s'", bucket_name, repo_name)
                except ClientError as create_exc:
                    # A concurrent first-upload for the same new project can win the
                    # race between our HeadBucket and CreateBucket calls — treat
                    # "someone already created it" as success, not failure.
                    create_code = create_exc.response["Error"]["Code"]
                    if create_code in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                        logger.debug(
                            "MinIO bucket '%s' created concurrently by another request", bucket_name
                        )
                    else:
                        raise LakeFSError(
                            f"MinIO bucket creation failed ({create_code}): {create_exc}"
                        ) from create_exc
            else:
                raise LakeFSError(f"MinIO bucket check failed ({code}): {exc}") from exc
    except LakeFSError:
        raise
    except Exception as exc:
        raise LakeFSError(f"MinIO autoprovision failed for bucket '{bucket_name}': {exc}") from exc


def ensure_repository(repo: str) -> None:
    """Autoprovision the MinIO bucket and LakeFS repository for repo if they don't exist.

    Called on-demand per project — there is no platform-wide default repository.
    """
    _ensure_minio_bucket(repo)
    resp = _api("GET", f"/repositories/{repo}")
    if resp.status_code == 404:
        body = {
            "name": repo,
            "storage_namespace": f"s3://{repo}-bucket",
            "default_branch": "main",
        }
        resp = _api("POST", "/repositories", json=body)
        if resp.status_code == 409:
            # Concurrent first-upload for the same new project can win the race
            # between our existence check and this create call — the repository
            # now exists either way, which is exactly what we wanted.
            logger.debug("LakeFS repository '%s' created concurrently by another request", repo)
        elif resp.status_code not in (200, 201):
            raise LakeFSError(f"Cannot create repository: {resp.text[:300]}")
        else:
            logger.info("Created LakeFS repository: %s", repo)
    elif resp.status_code != 200:
        raise LakeFSError(f"LakeFS unreachable [{resp.status_code}]: {resp.text[:200]}")


def list_repositories() -> List[str]:
    """Return the names of every provisioned LakeFS repository, fully paginated.

    Used by the /repositories discovery endpoint and the cross-repository
    catalog aggregate — each repository still gets its own individually
    repository-scoped SPARQL query, never an unscoped one.
    """
    names: List[str] = []
    after = ""
    while True:
        resp = _api("GET", "/repositories", params={"amount": 100, "after": after})
        if resp.status_code != 200:
            raise LakeFSError(f"List repositories failed [{resp.status_code}]: {resp.text[:300]}")
        body = resp.json()
        names.extend(r["id"] for r in body.get("results", []))
        pagination = body.get("pagination", {})
        if not pagination.get("has_more"):
            break
        after = pagination.get("next_offset", "")
    return names


class LakeFSConflictError(LakeFSError):
    """Raised when a create call targets something that already exists.

    Distinct from LakeFSError so routers can map it to HTTP 409 rather than 502.
    """


def create_repository(repo: str) -> None:
    """Strictly create a repository + its MinIO bucket; conflict if it exists.

    Deliberately NOT the same as ensure_repository(): that one is idempotent and
    backs autoprovisioning on first upload. This one exists so a caller can
    pre-register a project name and find out immediately that they typo'd it,
    instead of silently bringing a second repository into being.
    """
    resp = _api("GET", f"/repositories/{repo}")
    if resp.status_code == 200:
        raise LakeFSConflictError(f"Repository '{repo}' already exists")
    if resp.status_code != 404:
        raise LakeFSError(f"LakeFS unreachable [{resp.status_code}]: {resp.text[:200]}")

    _ensure_minio_bucket(repo)
    body = {
        "name": repo,
        "storage_namespace": f"s3://{repo}-bucket",
        "default_branch": "main",
    }
    resp = _api("POST", "/repositories", json=body)
    if resp.status_code == 409:
        raise LakeFSConflictError(f"Repository '{repo}' already exists")
    if resp.status_code not in (200, 201):
        raise LakeFSError(f"Cannot create repository: {resp.text[:300]}")
    logger.info("Created LakeFS repository: %s", repo)


def create_branch(repo: str, branch: str, source: str = "main") -> str:
    """Strictly create a branch off source; conflict if it already exists.

    Returns the new branch's head commit id.
    """
    validate_ref_name(branch, "branch")
    resp = _api("GET", f"/repositories/{repo}/branches/{branch}")
    if resp.status_code == 200:
        raise LakeFSConflictError(f"Branch '{branch}' already exists in '{repo}'")
    if resp.status_code != 404:
        raise LakeFSError(f"Branch check failed [{resp.status_code}]: {resp.text[:200]}")

    resp = _api(
        "POST",
        f"/repositories/{repo}/branches",
        json={"name": branch, "source": source},
    )
    if resp.status_code == 409:
        raise LakeFSConflictError(f"Branch '{branch}' already exists in '{repo}'")
    if 400 <= resp.status_code < 500:
        raise LakeFSValidationError(
            f"LakeFS rejected branch '{branch}': {resp.text[:200]}"
        )
    if resp.status_code not in (200, 201):
        raise LakeFSError(f"Cannot create branch '{branch}': {resp.text[:300]}")
    logger.info("Created LakeFS branch %s/%s from %s", repo, branch, source)
    return resp.text.strip().strip('"')


def create_tag(repo: str, tag: str, ref: str = "main") -> str:
    """Create an immutable tag pointing at ref (a branch name or commit id).

    Tags are the citable reference for a completed run. They are immutable by
    design: re-creating an existing tag raises LakeFSConflictError rather than
    silently repointing it, so a reference published in a paper cannot change
    meaning underneath the reader.

    Returns the commit id the tag resolves to.
    """
    validate_ref_name(tag, "tag")
    resp = _api("GET", f"/repositories/{repo}/tags/{tag}")
    if resp.status_code == 200:
        raise LakeFSConflictError(f"Tag '{tag}' already exists in '{repo}'")
    if resp.status_code != 404:
        raise LakeFSError(f"Tag check failed [{resp.status_code}]: {resp.text[:200]}")

    resp = _api("POST", f"/repositories/{repo}/tags", json={"id": tag, "ref": ref})
    if resp.status_code == 409:
        raise LakeFSConflictError(f"Tag '{tag}' already exists in '{repo}'")
    if resp.status_code not in (200, 201):
        raise LakeFSError(f"Cannot create tag '{tag}': {resp.text[:300]}")
    body = resp.json()
    commit_id = body.get("commit_id") or body.get("id", "unknown")
    logger.info("Created LakeFS tag %s/%s -> %s", repo, tag, commit_id)
    return commit_id


def list_tags(repo: str) -> List[dict]:
    """Return every tag in repo as {"tag": name, "commit_id": sha}, paginated."""
    tags: List[dict] = []
    after = ""
    while True:
        resp = _api("GET", f"/repositories/{repo}/tags", params={"amount": 100, "after": after})
        if resp.status_code != 200:
            raise LakeFSError(f"List tags failed [{resp.status_code}]: {resp.text[:300]}")
        body = resp.json()
        tags.extend(
            {"tag": t.get("id"), "commit_id": t.get("commit_id")}
            for t in body.get("results", [])
        )
        pagination = body.get("pagination", {})
        if not pagination.get("has_more"):
            break
        after = pagination.get("next_offset", "")
    return tags


def ensure_branch(repo: str, branch: str) -> None:
    if branch == "main":
        return
    validate_ref_name(branch, "branch")
    resp = _api("GET", f"/repositories/{repo}/branches/{branch}")
    if resp.status_code == 404:
        body = {"name": branch, "source": "main"}
        resp = _api(
            "POST",
            f"/repositories/{repo}/branches",
            json=body,
        )
        if 400 <= resp.status_code < 500:
            raise LakeFSValidationError(
                f"LakeFS rejected branch '{branch}': {resp.text[:200]}"
            )
        if resp.status_code not in (200, 201):
            raise LakeFSError(f"Cannot create branch '{branch}': {resp.text[:300]}")
    elif resp.status_code != 200:
        raise LakeFSError(f"Branch check failed [{resp.status_code}]: {resp.text[:200]}")


def read_object(repo: str, ref: str, path: str) -> bytes:
    """Fetch one object's bytes from LakeFS.

    Used by the catalog-backed scenario reference loader: once the catalog tells
    us which dataset defines a scenario, its blueprint has to be read back out
    of storage to be inflated against.
    """
    resp = _api(
        "GET",
        f"/repositories/{repo}/refs/{ref}/objects",
        params={"path": path},
    )
    if resp.status_code == 404:
        raise LakeFSError(f"Object not found: {repo}/{ref}/{path}")
    if resp.status_code != 200:
        raise LakeFSError(
            f"Object read failed [{resp.status_code}]: {resp.text[:200]}"
        )
    return resp.content


def delete_repository(repo: str, *, wait_seconds: int = 20) -> None:
    """Delete a LakeFS repository and wait for it to actually disappear.

    Tolerates an already-absent repository. The wait matters: LakeFS removes a
    repository asynchronously, so a caller that immediately recreates the same
    name races the deletion and gets a spurious 409. Polling until the GET
    returns 404 makes teardown synchronous from the caller's point of view.
    """
    resp = _api("DELETE", f"/repositories/{repo}")
    if resp.status_code not in (200, 202, 204, 404):
        raise LakeFSError(f"Cannot delete repository '{repo}': {resp.text[:300]}")

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if _api("GET", f"/repositories/{repo}").status_code == 404:
            logger.info("Deleted LakeFS repository '%s'", repo)
            return
        time.sleep(0.5)
    raise LakeFSError(
        f"Repository '{repo}' still present {wait_seconds}s after delete was accepted"
    )


def delete_minio_bucket(repo: str) -> int:
    """Empty and remove the repository's dedicated MinIO bucket.

    LakeFS refuses to recreate a repository whose storage namespace still holds
    objects ("storage namespace already in use"), so deleting the LakeFS
    repository without clearing its bucket makes the project name permanently
    unusable. Returns the number of objects removed.
    """
    bucket = f"{repo}-bucket"
    try:
        s3 = boto3.client(
            "s3",
            endpoint_url=settings.minio_url,
            aws_access_key_id=settings.minio_access_key,
            aws_secret_access_key=settings.minio_secret_key,
            region_name="us-east-1",
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        removed = 0
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket):
            for obj in page.get("Contents", []) or []:
                s3.delete_object(Bucket=bucket, Key=obj["Key"])
                removed += 1
        s3.delete_bucket(Bucket=bucket)
        logger.info("Deleted MinIO bucket '%s' (%d object(s))", bucket, removed)
        return removed
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        if code in ("NoSuchBucket", "404"):
            logger.info("MinIO bucket '%s' already absent", bucket)
            return 0
        raise LakeFSError(f"MinIO bucket teardown failed ({code}): {exc}") from exc


def delete_object(repo: str, branch: str, path: str) -> None:
    resp = _api(
        "DELETE",
        f"/repositories/{repo}/branches/{branch}/objects",
        params={"path": path},
    )
    if resp.status_code not in (200, 204):
        raise LakeFSError(f"Delete object failed [{resp.status_code}]: {resp.text[:300]}")


def commit_deletion(repo: str, branch: str, dataset_id: str) -> str:
    body = {
        "message": f"delete: dataset={dataset_id}",
        "metadata": {"dataset_id": dataset_id, "operation": "delete"},
    }
    resp = _api(
        "POST",
        f"/repositories/{repo}/branches/{branch}/commits",
        json=body,
    )
    if resp.status_code not in (200, 201):
        raise LakeFSError(f"Commit failed [{resp.status_code}]: {resp.text[:300]}")
    return resp.json().get("id", "unknown")


def rollback_upload(repo: str, branch: str, object_path: str, dataset_id: str) -> None:
    """Stage-delete object_path and commit the deletion to roll back a failed ingest.

    Called by the gateway atomicity handler when a Fuseki catalog write fails after
    a successful LakeFS upload. Raises LakeFSError on failure so the caller can log
    the orphaned-state condition.
    """
    try:
        delete_object(repo, branch, object_path)
        commit_deletion(repo, branch, dataset_id)
        logger.info(
            "Rollback committed for dataset %s (repo=%s branch=%s path=%s)",
            dataset_id, repo, branch, object_path,
        )
    except LakeFSError:
        raise
    except Exception as exc:
        raise LakeFSError(f"Rollback failed for dataset {dataset_id}: {exc}") from exc


def commit(repo: str, branch: str, dataset_id: str, owner: str, fmt: str, ingested_at: str, *, message: str = "") -> str:
    body = {
        "message": message or f"ingest: dataset={dataset_id} owner={owner} format={fmt}",
        "metadata": {
            "dataset_id": dataset_id,
            "owner": owner,
            "format": fmt,
            "ingested_at": ingested_at,
        },
    }
    resp = _api(
        "POST",
        f"/repositories/{repo}/branches/{branch}/commits",
        json=body,
    )
    if resp.status_code not in (200, 201):
        raise LakeFSError(f"Commit failed [{resp.status_code}]: {resp.text[:300]}")
    return resp.json().get("id", "unknown")


def merge_branch(repo: str, source: str, target: str = "main", message: str = "") -> str:
    body = {"message": message or f"merge: {source} → {target}"}
    resp = _api(
        "POST",
        f"/repositories/{repo}/refs/{source}/merge/{target}",
        json=body,
    )
    if resp.status_code not in (200, 201):
        raise LakeFSError(f"Merge {source} → {target} failed [{resp.status_code}]: {resp.text[:300]}")
    return resp.json().get("reference", "unknown")


def delete_branch(repo: str, branch: str) -> None:
    if branch == "main":
        raise LakeFSError("Cannot delete the main branch")
    resp = _api(
        "DELETE",
        f"/repositories/{repo}/branches/{branch}",
    )
    if resp.status_code not in (200, 204):
        raise LakeFSError(f"Delete branch '{branch}' failed [{resp.status_code}]: {resp.text[:300]}")
