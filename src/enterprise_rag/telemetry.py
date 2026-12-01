"""Structured, content-free logging and optional MLflow span export."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any


class EventFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "event": record.getMessage(),
                **getattr(record, "event", {}),
            }
        )


def configure_logging() -> None:
    """Enable structured project events without propagating SDK debug output."""
    parser_logger = logging.getLogger("pypdf")
    if not parser_logger.handlers:
        parser_logger.addHandler(logging.NullHandler())
    parser_logger.propagate = False
    logger = logging.getLogger("enterprise_rag")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(EventFormatter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class Tracer:
    """Send metadata-only spans to an explicitly configured MLflow destination."""

    def __init__(self, enabled: bool) -> None:
        self.mlflow: Any = None
        if enabled:
            import mlflow

            destination = os.getenv("MLFLOW_TRACKING_URI")
            if not destination:
                raise ValueError("Set MLFLOW_TRACKING_URI before enabling tracing")
            mlflow.set_tracking_uri(destination)
            mlflow.set_experiment(os.getenv("MLFLOW_EXPERIMENT_NAME", "enterprise-agentic-rag"))
            self.mlflow = mlflow

    @contextmanager
    def span(self, name: str, kind: str, **attributes: Any) -> Iterator[Any]:
        if self.mlflow is None:
            yield None
            return
        failure = None
        with self.mlflow.start_span(name, span_type=kind, attributes=attributes) as span:
            try:
                yield span
            except Exception as exc:
                span.set_attribute("error_type", type(exc).__name__)
                span.set_status("ERROR")
                failure = exc
        if failure is not None:
            raise failure

    def log_evaluation(self, report: dict, path: str) -> None:
        """Publish aggregate metrics and numeric per-case results."""
        if self.mlflow is None:
            return
        with self.mlflow.start_run(run_name="operational-qa-regression"):
            for strategy, metrics in report["retrieval"].items():
                self.mlflow.log_metrics(
                    {f"{strategy}_{key}": value for key, value in metrics.items()}
                )
            if challenge := report["retrieval_challenge"]:
                for strategy, metrics in challenge["retrieval"].items():
                    self.mlflow.log_metrics(
                        {f"challenge_{strategy}_{key}": value for key, value in metrics.items()}
                    )
            self.mlflow.log_metrics(
                {key: value for key, value in report["answer_metrics"].items() if value is not None}
            )
            self.mlflow.log_artifact(path)
        self.mlflow.flush_trace_async_logging()
