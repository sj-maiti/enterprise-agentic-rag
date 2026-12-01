"""Opt-in workload validation for the dedicated synthetic pilot namespace."""

import os
from dataclasses import replace
from time import monotonic

import pytest

from enterprise_rag.analytics import Statement
from enterprise_rag.cloud import Workspace
from enterprise_rag.config import Settings
from enterprise_rag.runtime import build_agent

pytestmark = pytest.mark.cloud
PILOT = "workspace.enterprise_rag_validation"
NETWORK_QUESTION = "What should I check before escalating network connectivity?"


def _pilot_settings() -> Settings:
    settings = Settings.from_env()
    if (
        settings.mode != "cloud"
        or f"{settings.catalog}.{settings.schema}" != PILOT
        or settings.index != f"{PILOT}.knowledge_index"
    ):
        pytest.fail("Configure the approved project namespace before running workload tests")
    return settings


@pytest.mark.parametrize(
    ("question", "source", "fragment"),
    [
        ("How many Atlas incidents were recorded in January 2026?", "tables/incidents.csv", "3."),
        (
            "What should I inspect before replaying a stalled Atlas ingestion?",
            "docs/atlas-replay.md",
            "dead-letter queue",
        ),
    ],
)
def test_hosted_model_response_is_used(request, question, source, fragment):
    if not request.config.getoption("--live-model"):
        pytest.skip("Enable approved model queries with --live-model")
    settings = _pilot_settings()
    if not settings.model:
        pytest.fail("Set the approved model endpoint")
    answer = build_agent(replace(settings, mlflow=False)).ask(question)
    assert answer.status == "answered"
    assert answer.composition == "model"
    assert (answer.model_tokens or 0) > 0
    assert {citation.path for citation in answer.citations} == {source}
    assert fragment in answer.text


def test_workload_sql_restrictions(request):
    if not request.config.getoption("--live-e2e"):
        pytest.skip("Enable the approved live workflow with --live-e2e")
    agent = build_agent(replace(_pilot_settings(), mlflow=False, model=""))
    for question in (
        "SELECT name FROM unapproved.audit",
        "DROP TABLE gold_incidents",
        "How many Atlas incidents were recorded excluding SEV1?",
    ):
        answer = agent.ask(question)
        assert answer.status in {"blocked", "abstained"}
        assert answer.tool_calls == 0
        assert not answer.citations
    approved = agent.ask("How many Atlas incidents were recorded in January 2026?")
    assert approved.status == "answered" and approved.tool_calls == 1
    assert [source.path for source in approved.citations] == ["tables/incidents.csv"]


def test_lifecycle_checkpoint(request):
    phase = request.config.getoption("--live-lifecycle")
    if phase is None:
        pytest.skip("Select the approved publication checkpoint with --live-lifecycle")
    agent = build_agent(replace(_pilot_settings(), model="", mlflow=False))
    answer = agent.ask(NETWORK_QUESTION)
    if phase == "initial":
        assert answer.status == "answered"
        assert [(source.path, source.version) for source in answer.citations] == [
            ("docs/network-triage.pdf", 1)
        ]
        return
    assert answer.status == "abstained" and not answer.citations
    if phase == "synced":
        revised = agent.ask("How do I confirm the silver checkpoint for Atlas ingestion replay?")
        added = agent.ask("How does Atlas Redis cache recovery use the golden key?")
        assert revised.status == added.status == "answered"
        assert [(source.path, source.version) for source in revised.citations] == [
            ("docs/atlas-replay.md", 2)
        ]
        assert {source.path for source in added.citations} == {"docs/atlas-redis.md"}


def test_changed_gold_emits_cdf_insertions_and_deletions(request):
    if request.config.getoption("--live-lifecycle") != "synced":
        pytest.skip("Check CDF at the synced checkpoint")
    settings = _pilot_settings()
    start = int(os.environ["RAG_CDF_START_VERSION"])
    end = int(os.environ["RAG_CDF_END_VERSION"])
    if not 0 <= start <= end <= start + 100:
        pytest.fail("Set a bounded Gold CDF version interval")
    client = Workspace()
    try:
        changes = client.execute_sql(
            settings.warehouse,
            Statement(
                f"SELECT path, _change_type FROM table_changes('{PILOT}.gold_chunks', "
                f"{start}, {end}) WHERE path IN ('docs/atlas-replay.md', "
                "'docs/atlas-redis.md', 'docs/network-triage.pdf') GROUP BY path, _change_type",
                (),
            ),
            12,
            monotonic() + settings.timeout_seconds,
        )
    finally:
        client.close()
    assert {tuple(row) for row in changes} >= {
        ("docs/atlas-replay.md", "insert"),
        ("docs/atlas-replay.md", "delete"),
        ("docs/atlas-redis.md", "insert"),
        ("docs/network-triage.pdf", "delete"),
    }


def test_cloud_query_persists_redacted_trace(request, monkeypatch):
    if not request.config.getoption("--live-tracing"):
        pytest.skip("Enable local tracing of the approved live workflow with --live-tracing")
    import mlflow
    from mlflow import MlflowClient

    settings = _pilot_settings()
    destination = os.environ.get("MLFLOW_TRACKING_URI", "")
    if not destination.startswith("sqlite:///"):
        pytest.fail("Configure a local SQLite tracking database for the pilot")
    monkeypatch.setenv("MLFLOW_EXPERIMENT_NAME", "enterprise-rag-cloud-validation")
    old_uri = mlflow.get_tracking_uri()
    try:
        answer = build_agent(replace(settings, mlflow=True)).ask(
            "How many Atlas incidents were recorded in January 2026?"
        )
        assert answer.status == "answered"
        mlflow.flush_trace_async_logging()
        client = MlflowClient(tracking_uri=destination)
        experiment = client.get_experiment_by_name("enterprise-rag-cloud-validation")
        traces = client.search_traces(locations=[experiment.experiment_id], max_results=20)
        matching = [trace.to_json() for trace in traces if answer.request_id in trace.to_json()]
        assert matching and all("Recorded incidents for atlas" not in row for row in matching)
    finally:
        mlflow.set_tracking_uri(old_uri)
