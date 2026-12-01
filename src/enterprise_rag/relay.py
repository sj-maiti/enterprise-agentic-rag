"""Publish an authenticated S3 or local inventory into a managed UC volume."""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from time import monotonic
from urllib.parse import quote
from uuid import uuid4

import boto3
from botocore.config import Config

from enterprise_rag.cloud import Workspace
from enterprise_rag.ingestion import (
    FORMATS,
    MAX_BYTES,
    MAX_FILES,
    MAX_SNAPSHOT_BYTES,
    Object,
    now,
    safe_path,
)
from enterprise_rag.lakehouse import volume_path

FILES = "/api/2.0/fs/files"
DIRECTORIES = "/api/2.0/fs/directories"


def read_s3(
    bucket: str,
    prefix: str,
    *,
    expected_owner: str | None = None,
    client=None,
) -> tuple[Object, ...]:
    """Read and recheck a prefix inventory using the AWS default credential chain."""
    if not prefix or prefix.startswith("/") or not prefix.endswith("/"):
        raise ValueError("Set a nonempty, slash-terminated S3 prefix")
    if expected_owner is not None and not re.fullmatch(r"[0-9]{12}", expected_owner):
        raise ValueError("Expected a 12-digit S3 owner identifier")
    owner_constraint = {"ExpectedBucketOwner": expected_owner} if expected_owner else {}
    if client is None:
        client = boto3.Session().client(
            "s3",
            config=Config(
                connect_timeout=4,
                read_timeout=8,
                retries={"total_max_attempts": 2, "mode": "standard"},
            ),
        )
    paginator = client.get_paginator("list_objects_v2")

    def inventory() -> dict[str, tuple]:
        objects = {}
        seen = set()
        total = 0
        for page in paginator.paginate(
            Bucket=bucket,
            Prefix=prefix,
            PaginationConfig={"PageSize": 200, "MaxItems": 2001},
            **owner_constraint,
        ):
            if page.get("NextToken") or len(seen) > 2000:
                raise ValueError("S3 prefix exceeds maximum inventory size")
            for item in page.get("Contents", []):
                key = item["Key"]
                if key in seen or not key.startswith(prefix):
                    raise ValueError("Inconsistent S3 listing")
                seen.add(key)
                relative = key.removeprefix(prefix)
                if PurePosixPath(relative).suffix.lower() not in FORMATS:
                    continue
                name = safe_path(relative)
                size = item["Size"]
                total += size
                if size > MAX_BYTES or total > MAX_SNAPSHOT_BYTES or len(objects) >= MAX_FILES:
                    raise ValueError("S3 inventory exceeds size limit")
                objects[name] = (item["ETag"], size, item["LastModified"])
        if len(seen) > 2000 or len({key.casefold() for key in objects}) != len(objects):
            raise ValueError("S3 inventory exceeds limits or contains duplicate paths")
        return objects

    listing = inventory()
    result = []
    for name, (etag, size, modified) in sorted(listing.items()):
        item = client.get_object(Bucket=bucket, Key=prefix + name, IfMatch=etag, **owner_constraint)
        body = item["Body"]
        try:
            content = body.read(MAX_BYTES + 1)
        finally:
            body.close()
        if len(content) != size or item.get("ETag") != etag:
            raise ValueError("S3 object changed while reading")
        result.append(Object(name, content, modified.isoformat()))
    if inventory() != listing:
        raise ValueError("S3 prefix changed while reading; retry from the authoritative snapshot")
    return tuple(result)


def publish_volume(
    workspace: Workspace,
    base: str,
    objects: tuple[Object, ...],
    *,
    allow_empty: bool = False,
) -> str:
    """Publish a fresh, immutable generation and write the content manifest last."""
    root = volume_path(base) + "/snapshot-" + uuid4().hex
    if not objects and not allow_empty:
        raise ValueError("Publishing an empty snapshot requires explicit permission")
    names = {safe_path(item.path).casefold() for item in objects}
    if len(names) != len(objects) or len(names) > MAX_FILES:
        raise ValueError("Duplicate or excessive relay object paths")
    if (
        any(
            len(item.content) > MAX_BYTES or PurePosixPath(item.path).suffix.lower() not in FORMATS
            for item in objects
        )
        or sum(len(item.content) for item in objects) > MAX_SNAPSHOT_BYTES
    ):
        raise ValueError("Relay inventory exceeds permitted formats or byte limits")
    published_at = now()
    deadline = monotonic() + 180
    directories = {root}
    for obj in objects:
        parent = (PurePosixPath(root) / obj.path).parent
        while str(parent) != root:
            directories.add(str(parent))
            parent = parent.parent
    for directory in sorted(directories, key=lambda name: (name.count("/"), name)):
        workspace.request("PUT", DIRECTORIES + quote(directory, safe="/"), deadline)
    for item in objects:
        workspace.request(
            "PUT", FILES + quote(f"{root}/{item.path}", safe="/"), deadline, content=item.content
        )
    marker = json.dumps(
        {
            "published_at": published_at,
            "objects": {
                item.path: {"content_hash": item.content_hash, "modified_at": item.modified_at}
                for item in objects
            },
        },
        sort_keys=True,
    )
    workspace.request(
        "PUT", FILES + quote(f"{root}/.ready.json", safe="/"), deadline, content=marker.encode()
    )
    return root
