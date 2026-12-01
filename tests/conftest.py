"""Deterministic fixtures and explicit live test selection."""

import pytest

from enterprise_rag.config import Settings
from enterprise_rag.store import ingest
from enterprise_rag.synthetic import generate


def pytest_addoption(parser):
    parser.addoption("--live-readonly", action="store_true", help="Probe live Databricks metadata")
    parser.addoption("--live-e2e", action="store_true", help="Query the configured deployed data")
    parser.addoption(
        "--live-s3", action="store_true", help="Read an authorized synthetic S3 prefix"
    )
    parser.addoption(
        "--live-model", action="store_true", help="Require accepted hosted composition"
    )
    parser.addoption(
        "--live-tracing", action="store_true", help="Trace the approved cloud query locally"
    )
    parser.addoption(
        "--live-lifecycle",
        choices=("initial", "pre-sync", "synced"),
        help="Verify the approved cloud pilot at one lifecycle checkpoint",
    )


@pytest.fixture
def corpus(tmp_path):
    source = generate(tmp_path / "source")
    settings = Settings(state=tmp_path / "lakehouse.sqlite")
    return source, settings


@pytest.fixture
def populated(corpus):
    source, settings = corpus
    ingest(source, settings)
    return source, settings
