# Testing

Install all extras for tests. The default suite skips live workloads. The contract tests use in-process fakes for wire-format expectations. Databricks live tests use unified authentication and make separate requests.

```powershell
uv sync --locked --all-extras
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync pytest -m "not cloud" --cov=enterprise_rag --cov-report=term
uv run --no-sync enterprise-rag evaluate --report .state/evaluation.json
```

| Suite | Coverage |
| --- | --- |
| Unit | SQL policy, typed parameters, instruction patterns, forged model citations and path validation |
| Local integration | Ingestion formats, reruns, add/update/delete, quarantine, concurrent ingestion, evidence checks and MLflow SQLite traces |
| Local end to end | CLI entry points, Streamlit interaction, cited combined response and deterministic evaluation |
| Offline contracts | CDF index request, stale index candidate rejection, SQL cancellation and caps, conditional S3 reads, manifest publication order, and workspace namespace isolation |
| Live metadata | Authenticated Databricks identity, Unity Catalog metadata, warehouse, AI Search, Model Serving and Apps metadata |
| Live S3 | An authorized synthetic prefix read through temporary AWS credentials |
| Live workload | Deployed document, analytics, combined and abstention questions, with expected citation paths |
| Live pilot lifecycle | Initial, pre-sync and synced checkpoints, CDF changes, accepted hosted composition, and local traces from real cloud requests |

```powershell
uv run --no-sync pytest -m cloud --live-readonly
# After deploying the workload and configuring RAG_MODE=cloud
uv run --no-sync pytest -m cloud --live-e2e
# After seeding an authorized S3 test prefix and setting RAG_S3_TEST_BUCKET, RAG_S3_TEST_PREFIX and RAG_S3_EXPECTED_OWNER
uv run --no-sync pytest -m cloud --live-s3
# For the approved project workload only
uv run --no-sync pytest -m cloud --live-model
uv run --no-sync pytest -m cloud --live-lifecycle initial
uv run --no-sync pytest -m cloud --live-tracing
```

The evaluation uses a clean temporary lakehouse and the labeled cases in `evaluation/cases.json`. The second corpus in `evaluation/retrieval_challenge.json` adds related but incorrect passages, paraphrases, exact identifiers, and questions with multiple relevant sources. It reports document Recall@K, Recall@1, MRR@K and nDCG@K over the top K returned chunks, plus per-query source orders and agreement across strategies. Repeated chunks from one source earn relevance credit once. Answer scoring checks expected fragments, status, route, exact citation sources and extractive support.

## Local MLflow

```powershell
New-Item -ItemType Directory -Force .state | Out-Null
$trackingPath = (Join-Path (Get-Location).Path '.state/mlflow.db').Replace('\', '/')
$env:MLFLOW_TRACKING_URI = "sqlite:///$trackingPath"
$env:RAG_MLFLOW = 'true'
uv run --no-sync enterprise-rag evaluate
uv run --no-sync mlflow ui --backend-store-uri $env:MLFLOW_TRACKING_URI --host 127.0.0.1
```

The trace store receives metadata-only spans. The evaluation also logs a run with aggregate metrics and attaches the machine-readable report. Inspect the resulting traces and run in the MLflow UI.

## Local Delta CDF probe

The release probe runs a real local Delta table using the project’s generated Gold chunks. It verifies inserts, deletes and a no-op rerun. It runs in an isolated tool directory outside the package's runtime dependencies.

```powershell
uv pip install --target .state/delta-rs-tools --python 3.12 'deltalake==1.5.0'
$env:PYTHONPATH = (Resolve-Path .state/delta-rs-tools).Path
uv run --no-sync python deploy/validate_delta_local.py --engine delta-rs --work (Join-Path '.state' ([guid]::NewGuid().ToString('N'))) --report .state/delta-rs-validation.json
Remove-Item Env:PYTHONPATH
```

This checks Delta storage and CDF locally. The same probe accepts `--engine spark` on a host with a supported Java, Spark and Delta installation and the filesystem helpers Spark requires. The Windows release run passed the Spark SQL smoke and hit the Hadoop native dependency at the local Delta write. Use the approved Databricks workload tests to verify Unity Catalog policies, workspace execution and AI Search.

GitHub Actions runs the same offline checks on Windows and Linux and scans source plus Git history with Gitleaks. Release evidence for this workspace is in [Validation report](VALIDATION_REPORT.md).
