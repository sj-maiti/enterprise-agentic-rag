"""Exercise genuine local MLflow persistence and redacted span metadata."""

from dataclasses import replace

import mlflow
import pytest
from mlflow import MlflowClient

from enterprise_rag.runtime import build_agent


@pytest.mark.integration
def test_local_mlflow_trace_omits_question_and_evidence(populated, tmp_path, monkeypatch):
    _, settings = populated
    uri = f"sqlite:///{(tmp_path / 'tracking.db').as_posix()}"
    old_uri = mlflow.get_tracking_uri()
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    monkeypatch.setenv("MLFLOW_EXPERIMENT_NAME", "operational-regression")
    monkeypatch.setenv("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "false")
    try:
        answer = build_agent(replace(settings, mlflow=True)).ask(
            "How do I replay a stalled Atlas ingestion?"
        )
        assert answer.status == "answered"
        client = MlflowClient(tracking_uri=uri)
        experiment = client.get_experiment_by_name("operational-regression")
        traces = client.search_traces(locations=[experiment.experiment_id])
        assert len(traces) == 1
        assert {span.name for span in traces[0].data.spans} == {
            "operational_qa",
            "intent",
            "document_retrieval",
        }
        serialized = traces[0].to_json()
        assert "stalled Atlas ingestion" not in serialized and "dead-letter queue" not in serialized
    finally:
        mlflow.set_tracking_uri(old_uri)
