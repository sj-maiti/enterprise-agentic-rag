"""Run the installed CLI, Streamlit view and reproducible evaluation."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from enterprise_rag.config import Settings
from enterprise_rag.evaluation import evaluate

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[1]


def test_cli_public_commands(tmp_path):
    env = {
        **os.environ,
        "RAG_MODE": "local",
        "RAG_STATE": str(tmp_path / "db.sqlite"),
        "RAG_MLFLOW": "false",
    }
    path = str(tmp_path / "demo")

    def run(*command):
        response = subprocess.run(
            [sys.executable, "-m", "enterprise_rag.cli", *command],
            env=env,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return json.loads(response.stdout)

    run("generate", "--source", path)
    assert run("ingest", "--source", path)["added"] == 13
    assert run("ingest", "--source", path)["unchanged"] == 13
    result = run("ask", "How do I replay a stalled Atlas ingestion?")
    assert result["status"] == "answered" and result["citations"][0]["version"] == 1


def test_streamlit_answers_with_evidence_and_diagnostics(populated, monkeypatch):
    _, settings = populated
    monkeypatch.setenv("RAG_MODE", "local")
    monkeypatch.setenv("RAG_MLFLOW", "false")
    monkeypatch.setenv("RAG_STATE", str(settings.state))
    app = AppTest.from_file(ROOT / "app.py", default_timeout=20).run()
    assert not app.exception
    assert app.title[0].value == "Northstar Operations"
    app.button[2].click().run()
    assert not app.exception
    assert any("55 minutes" in element.value for element in app.text)
    assert any("docs/atlas-replay.md" in element.label for element in app.expander)
    assert any("Request diagnostics" == element.label for element in app.expander)


def test_evaluation_regression(tmp_path):
    report = evaluate(
        ROOT / "evaluation" / "cases.json",
        tmp_path / "evaluation.json",
        Settings(),
        ROOT / "evaluation" / "retrieval_challenge.json",
    )
    failed_ids = [
        case["id"]
        for case in report["case_results"]
        if not (case["answer_correct"] and case["route_correct"] and case["citation_complete"])
    ]
    assert not failed_ids
    assert report["passed"]
    challenge = report["retrieval_challenge"]
    assert challenge["agreement"]["queries"] == 12
    assert challenge["agreement"]["all_strategies_same_order"] < 12
    for rows in challenge["case_results"].values():
        for row in rows:
            if len(row["expected_sources"]) > 1:
                assert row["recall_at_1"] <= 0.5


def test_single_case_evaluation_leaves_unmeasured_metrics_empty(tmp_path):
    cases = tmp_path / "cases.json"
    cases.write_text(
        json.dumps(
            [
                {
                    "id": "single",
                    "question": "How many Atlas incidents were recorded?",
                    "intent": "analytics",
                    "status": "answered",
                    "sources": ["tables/incidents.csv"],
                    "contains": ["3."],
                }
            ]
        ),
        encoding="utf-8",
    )
    result = evaluate(cases, tmp_path / "result.json", Settings())
    assert result["passed"] and result["retrieval"] == {}
    assert result["answer_metrics"]["abstention_accuracy"] is None
    assert result["answer_metrics"]["latency_p95_ms"] == result["answer_metrics"]["latency_p50_ms"]
