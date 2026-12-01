"""Offline contract tests for Databricks responses and S3 relay publication."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO
from time import monotonic

import pytest

from enterprise_rag.analytics import Statement
from enterprise_rag.cloud import (
    CloudError,
    DatabricksIndex,
    ServingComposer,
    Workspace,
    create_index,
)
from enterprise_rag.config import Settings
from enterprise_rag.ingestion import Object
from enterprise_rag.lakehouse import verify_publication_order, volume_path
from enterprise_rag.relay import publish_volume, read_s3
from enterprise_rag.runtime import build_agent


def test_cloud_index_drops_stale_and_malformed_ids():
    old, active = "a" * 64, "b" * 64

    class FakeWorkspace:
        def request(self, method, path, deadline, *, payload, retry):
            assert method == "POST" and path.endswith("/query") and retry
            assert payload["query_type"] == "HYBRID"
            assert json.loads(payload["filters_json"]) == {"service": ["atlas", "shared"]}
            return {
                "manifest": {"columns": [{"name": "score"}, {"name": "chunk_id"}]},
                "result": {"data_array": [[0.99, old], [0.95, "bogus"], [0.9, active]]},
            }

        def execute_sql(self, warehouse, statement, rows, deadline):
            assert "gold_verified_chunks" in statement.sql
            assert old not in statement.sql and "bogus" not in dict(statement.parameters).values()
            assert rows == 2
            return [[active, "source", "docs/test.md", "2", "0", "1", "atlas", "Updated text"]]

    settings = Settings(
        mode="cloud",
        catalog="demo",
        schema="knowledge",
        warehouse="fixture",
        index="demo.knowledge.docs",
    )
    hits = DatabricksIndex(FakeWorkspace(), settings).search(
        "Atlas updated",
        3,
        "atlas",
        "hybrid",
        monotonic() + 10,
    )
    assert [(hit.chunk.chunk_id, hit.chunk.version) for hit in hits] == [(active, 2)]


def test_cloud_sql_caps_and_cancels():
    class Stub:
        def request(self, method, url, deadline, *, payload):
            assert payload["on_wait_timeout"] == "CANCEL"
            assert payload["row_limit"] == 2 and payload["byte_limit"] == 64000
            assert payload["parameters"] == [{"name": "x", "type": "STRING", "value": "sample"}]
            return {"status": {"state": "SUCCEEDED"}, "manifest": {"truncated": True}}

    with pytest.raises(CloudError, match="result_truncated"):
        Workspace.execute_sql(
            Stub(), "fixture", Statement("SELECT :x", (("x", "sample"),)), 2, monotonic() + 10
        )


def test_triggered_index_uses_cdf_source():
    class Stub:
        def request(self, method, path, deadline, *, payload):
            return payload

    result = create_index(
        Stub(),
        endpoint="search",
        embedding="embedding",
        catalog="demo",
        schema="knowledge",
        index="demo.knowledge.docs",
        deadline=monotonic() + 10,
    )
    assert result["index_type"] == "DELTA_SYNC"
    assert result["delta_sync_index_spec"]["pipeline_type"] == "TRIGGERED"
    assert result["delta_sync_index_spec"]["source_table"] == "demo.knowledge.gold_chunks"


class FakeS3:
    def __init__(self, changing=False, expected_owner=None):
        self.modified = datetime(2026, 1, 1, tzinfo=UTC)
        self.list_count = 0
        self.changing = changing
        self.expected_owner = expected_owner

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, **kwargs):
        assert kwargs["Prefix"] == "synthetic/"
        assert kwargs.get("ExpectedBucketOwner") == self.expected_owner
        self.list_count += 1
        if self.changing and self.list_count == 2:
            return [{}]
        return [
            {
                "Contents": [
                    {
                        "Key": "synthetic/docs/a.txt",
                        "Size": 4,
                        "ETag": '"version-a"',
                        "LastModified": self.modified,
                    }
                ]
            }
        ]

    def get_object(self, **kwargs):
        assert kwargs["IfMatch"] == '"version-a"'
        assert kwargs.get("ExpectedBucketOwner") == self.expected_owner
        return {"Body": BytesIO(b"text"), "ETag": '"version-a"'}


def test_s3_conditional_read_and_rescan():
    result = read_s3("example", "synthetic/", client=FakeS3())
    assert result == (Object("docs/a.txt", b"text", "2026-01-01T00:00:00+00:00"),)
    with pytest.raises(ValueError, match="changed"):
        read_s3("example", "synthetic/", client=FakeS3(changing=True))


def test_s3_applies_owner_constraint_to_list_and_read():
    owner = "0" * 12
    assert read_s3(
        "example", "synthetic/", expected_owner=owner, client=FakeS3(expected_owner=owner)
    )
    with pytest.raises(ValueError, match="owner"):
        read_s3("example", "synthetic/", expected_owner="invalid", client=FakeS3())


def test_volume_commits_manifest_after_contents():
    writes = []

    class Stub:
        def request(self, method, path, deadline, *, content=None):
            assert method == "PUT"
            writes.append((path, content))

    obj = Object("docs/a.txt", b"text", "2026-01-01T00:00:00+00:00")
    stage = publish_volume(Stub(), "/Volumes/demo/knowledge/landing", (obj,))
    assert len(writes) == 4 and stage.startswith("/Volumes/demo/knowledge/landing/snapshot-")
    assert writes[2][0].endswith("docs/a.txt") and writes[2][1] == obj.content
    assert writes[3][0].endswith(".ready.json")
    marker = json.loads(writes[3][1])
    assert datetime.fromisoformat(marker["published_at"]).utcoffset() == UTC.utcoffset(None)
    assert marker["objects"] == {
        obj.path: {"content_hash": obj.content_hash, "modified_at": obj.modified_at}
    }
    with pytest.raises(ValueError):
        volume_path("/Volumes/demo/knowledge/landing/../other")


def test_publication_order_allows_replay_of_current_only():
    older, current = "2026-01-01T00:00:00.000000+00:00", "2026-01-02T00:00:00.000000+00:00"
    verify_publication_order(current, "same", current, "same")
    verify_publication_order(current, "next", older, "previous")
    with pytest.raises(ValueError, match="older"):
        verify_publication_order(older, "old", current, "current")
    with pytest.raises(ValueError, match="reused"):
        verify_publication_order(current, "edited", current, "original")


def test_cloud_settings_require_one_namespace():
    with pytest.raises(ValueError, match="share one namespace"):
        Settings(
            mode="cloud",
            catalog="demo",
            schema="knowledge",
            warehouse="fixture",
            index="demo.other.knowledge_index",
        )


def test_serving_adapter_accepts_grounded_provider_output(populated):
    _, settings = populated

    class Stub:
        def request(self, method, path, deadline, *, payload):
            assert method == "POST" and path == "/serving-endpoints/pilot/invocations"
            assert "tools" not in payload
            model_input = json.loads(payload["messages"][1]["content"])
            cited = model_input["evidence"][0]
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                [{"evidence_id": cited["id"], "quote": cited["text"]}]
                            )
                        }
                    }
                ],
                "usage": {"total_tokens": 49},
            }

    agent = build_agent(settings)
    agent.composer = ServingComposer(Stub(), replace(settings, model="pilot"))
    answer = agent.ask("How many Atlas incidents were recorded?")
    assert answer.composition == "model"
    assert answer.model_tokens == 49
    assert answer.citations[0].path == "tables/incidents.csv"
    assert "3. [S1]" in answer.text
