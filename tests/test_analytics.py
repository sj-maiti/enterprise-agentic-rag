"""Test allowlist rejection and independent SQLite enforcement."""

import sqlite3
from time import monotonic

import pytest

from enterprise_rag.analytics import (
    Analytics,
    MetricRequest,
    Statement,
    compile_metric,
    local_executor,
    validate_statement,
)


@pytest.mark.parametrize(
    "query",
    [
        "DROP TABLE gold_incidents",
        "DELETE FROM gold_incidents",
        "SELECT * FROM bronze_objects",
        "SELECT * FROM sqlite_master",
        "SELECT load_extension('synthetic')",
        "SELECT COUNT(*) FROM gold_incidents; SELECT 1",
        "SELECT COUNT(*) FROM gold_incidents UNION SELECT 1",
        "PRAGMA writable_schema=ON",
        "ATTACH DATABASE ':memory:' AS other",
    ],
)
def test_policy_rejects_unreviewed_sql(query):
    request = MetricRequest("incident_count")
    with pytest.raises(ValueError, match="rejected"):
        validate_statement(Statement(query, ()), request)


@pytest.mark.parametrize(
    "query",
    [
        "DROP TABLE gold_incidents",
        "SELECT content FROM bronze_objects",
        "PRAGMA schema_version",
        "SELECT hex(1)",
    ],
)
def test_sqlite_secondary_boundary(populated, query):
    _, settings = populated
    with pytest.raises(sqlite3.DatabaseError):
        local_executor(settings.state)(Statement(query, ()), 1, monotonic() + 5)


@pytest.mark.parametrize(
    "request_value",
    [
        MetricRequest("read_files"),
        MetricRequest("incident_count", "novel"),
        MetricRequest("incident_count", "atlas' OR 1=1 --"),
        MetricRequest("avg_latency", severity="sev1"),
        MetricRequest("incident_count", start="2026-01-01", end="2025-01-01"),
        MetricRequest("asset_count", start="2026-01-01", end="2026-02-01"),
    ],
)
def test_argument_validation(request_value):
    with pytest.raises(ValueError):
        compile_metric(request_value)


def test_named_bindings_and_timeout(populated):
    _, settings = populated
    request = MetricRequest("incident_count", "atlas", start="2026-01-01", end="2026-02-01")
    statement = compile_metric(request)
    assert statement.parameters == (
        ("service", "atlas"),
        ("start", "2026-01-01"),
        ("end", "2026-02-01"),
    )
    assert "atlas" not in statement.sql
    analytics = Analytics(local_executor(settings.state), 5)
    with pytest.raises(TimeoutError):
        analytics.run(request, monotonic() - 1, "expired")
    result = analytics.run(request, monotonic() + 5, "active")
    assert result.version == 1
    assert result.path == "tables/incidents.csv"
    assert result.answer.endswith(": 3.")
