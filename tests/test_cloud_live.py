"""Authenticated live checks, skipped unless explicitly requested."""

import os
from time import monotonic

import pytest

from enterprise_rag.cloud import Workspace
from enterprise_rag.config import Settings
from enterprise_rag.runtime import build_agent

pytestmark = pytest.mark.cloud


@pytest.fixture
def workspace(request):
    if not request.config.getoption("--live-readonly"):
        pytest.skip("Enable authenticated workspace reads with --live-readonly")
    client = Workspace()
    try:
        yield client
    finally:
        client.close()


@pytest.mark.parametrize(
    ("path", "field"),
    [
        ("/api/2.0/preview/scim/v2/Me", "userName"),
        ("/api/2.1/unity-catalog/catalogs", "catalogs"),
        ("/api/2.1/unity-catalog/storage-credentials", "storage_credentials"),
        ("/api/2.1/unity-catalog/external-locations", "external_locations"),
        ("/api/2.0/sql/warehouses", "warehouses"),
        ("/api/2.0/serving-endpoints", "endpoints"),
        ("/api/2.0/apps", None),
    ],
)
def test_workspace_metadata(workspace, path, field):
    response = workspace.request("GET", path, monotonic() + 20, retry=True)
    assert isinstance(response, dict)
    if field:
        assert response.get(field) is not None


def test_ai_search_inventory(workspace):
    response = workspace.request("GET", "/api/2.0/vector-search/endpoints", monotonic() + 20)
    assert isinstance(response.get("endpoints", []), list)


def test_authorized_s3_snapshot(request):
    if not request.config.getoption("--live-s3"):
        pytest.skip("Enable synthetic S3 prefix reads with --live-s3")
    from enterprise_rag.relay import read_s3

    bucket, prefix = os.getenv("RAG_S3_TEST_BUCKET"), os.getenv("RAG_S3_TEST_PREFIX")
    if not bucket or not prefix:
        pytest.fail("Set RAG_S3_TEST_BUCKET and RAG_S3_TEST_PREFIX")
    owner = os.getenv("RAG_S3_EXPECTED_OWNER")
    if not owner:
        pytest.fail("Set the approved S3 bucket owner in RAG_S3_EXPECTED_OWNER")
    objects = read_s3(bucket, prefix, expected_owner=owner)
    assert {item.path for item in objects}.issuperset(
        {
            "docs/atlas-replay.md",
            "docs/network-triage.pdf",
            "tables/incidents.csv",
        }
    )


@pytest.mark.parametrize(
    ("question", "status", "paths"),
    [
        (
            "How many Atlas incidents were recorded in January 2026?",
            "answered",
            {"tables/incidents.csv"},
        ),
        ("How do I replay a stalled Atlas ingestion?", "answered", {"docs/atlas-replay.md"}),
        (
            "What was total Atlas downtime and how do I replay stalled Atlas ingestion?",
            "answered",
            {"tables/incidents.csv", "docs/atlas-replay.md"},
        ),
        ("How do I configure a quantum entanglement controller?", "abstained", set()),
    ],
)
def test_deployed_answer(request, question, status, paths):
    if not request.config.getoption("--live-e2e"):
        pytest.skip("Enable workload queries with --live-e2e")
    settings = Settings.from_env()
    assert settings.mode == "cloud"
    answer = build_agent(settings).ask(question)
    assert answer.status == status
    assert {source.path for source in answer.citations} == paths
