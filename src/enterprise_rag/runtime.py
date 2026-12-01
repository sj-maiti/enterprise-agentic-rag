"""Construct the app from validated environment settings."""

from __future__ import annotations

from enterprise_rag.agent import Agent
from enterprise_rag.analytics import Analytics, local_executor
from enterprise_rag.config import Settings
from enterprise_rag.retrieval import LocalIndex
from enterprise_rag.telemetry import Tracer


def build_agent(settings: Settings) -> Agent:
    """Select the local or cloud adapters at the composition root."""
    tracer = Tracer(settings.mlflow)
    if settings.mode == "local":
        return Agent(
            settings,
            LocalIndex(settings.state),
            Analytics(local_executor(settings.state), settings.sql_rows),
            tracer,
        )
    from enterprise_rag.cloud import DatabricksIndex, ServingComposer, Workspace

    workspace = Workspace()

    def execute(statement, rows, deadline):
        return workspace.execute_sql(settings.warehouse, statement, rows, deadline)

    analytics = Analytics(execute, settings.sql_rows, (settings.catalog, settings.schema))
    composer = ServingComposer(workspace, settings) if settings.model else None
    return Agent(settings, DatabricksIndex(workspace, settings), analytics, tracer, composer)
