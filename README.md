# Enterprise Knowledge Intelligence Platform v1.0.0

Northstar Operations is a knowledge assistant for a fictional enterprise. It answers questions about runbooks, incidents and operational metrics with citations to the exact document revision or structured snapshot. A bounded workflow retrieves documents, runs a read-only aggregate, or combines both in one response.

## Architecture

```mermaid
flowchart LR
    A[Synthetic source snapshot] --> B[Validate, version and chunk]
    B --> C[Bronze, Silver and Gold]
    C --> D[Semantic and hybrid retrieval]
    C --> E[Allowlisted SQL analytics]
    D --> F[Evidence verification]
    E --> F
    F --> G[Cited answer or abstention]
    G --> H[Streamlit and CLI]
    F --> I[Redacted MLflow traces]
```

Python ingests PDF, Markdown, text, JSON and CSV into a versioned SQLite lakehouse. It deduplicates raw objects, quarantines invalid inputs and withdraws superseded chunks from retrieval. The local ranker uses TF-IDF with truncated SVD and optionally combines it with BM25 through reciprocal rank fusion. SQL uses typed requests and parameterized templates, with a second read-only SQLite authorization check. Document citations include revision, page and chunk. Analytics citations identify the source revision.

The cloud adapters target an IAM-authenticated S3 relay into a managed volume, Spark and Delta in Unity Catalog, triggered Databricks AI Search, Model Serving and Databricks Apps. The cloud query verifies that candidate chunks are active before citing them. [Architecture details](ARCHITECTURE.md) · [Data model](DATA_MODEL.md)

| Validation | Scope |
| --- | --- |
| Local application | Full synthetic ingestion lifecycle, semantic and hybrid search, read-only SQL, citations, abstention, Streamlit and MLflow |
| Local data engines | Apache Spark SQL smoke test and a real Delta change-feed test with delta-rs. The Windows Spark Delta writer requires native Hadoop helpers. |
| Authenticated Databricks metadata | Eight API checks passed for workspace identity, Unity Catalog, SQL warehouses, AI Search, Model Serving and Apps. |
| Pending live workloads | AWS S3 relay, Spark/Delta publication in Unity Catalog, AI Search sync, hosted model generation and deployed Apps. These require credential refresh or scoped approval. |

## Run the demo

Use Python 3.12 and uv. From the repository root in PowerShell:

```powershell
uv sync --locked --all-extras
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv run --no-sync enterprise-rag generate
uv run --no-sync enterprise-rag ingest
uv run --no-sync streamlit run app.py --server.address 127.0.0.1
```

Open `http://127.0.0.1:8501` and select **Combined evidence** in the sidebar. The app reports **55 minutes** of recorded Atlas downtime and cites the Atlas replay runbook. Expand the cited sources and **Request diagnostics** to inspect the evidence, route and composition method. Select **Runbook** or **Operational metric** to exercise the individual routes. Ask “How do I connect a quantum controller?” to see an abstention.

```powershell
uv run --no-sync enterprise-rag ask "What was total Atlas downtime and how do I replay stalled Atlas ingestion?"
uv run --no-sync enterprise-rag evaluate --report .state/demo-evaluation.json
uv run --no-sync pytest -m "not cloud"
```

Supported analytics include incident and asset counts, total downtime or requests, and average latency. Filters cover service, a named month and year, incident severity and asset environment where applicable.

## Measured results

The local release suite passed **71 offline tests** and **32 answer regression cases**. The original 13 retrieval queries returned identical source orders across the three strategies. The 12-query challenge adds hard negatives, paraphrases, exact identifiers and multi-source judgments.

| Challenge strategy | Recall@4 | Recall@1 | MRR@4 | nDCG@4 |
| --- | ---: | ---: | ---: | ---: |
| Latent semantic | 1.000 | 0.667 | 0.854 | 0.881 |
| Hybrid fusion | 1.000 | 0.667 | 0.854 | 0.881 |
| Hybrid plus proximity reranking | 1.000 | 0.458 | 0.729 | 0.800 |

The proximity reranker promoted distractors such as a decommission procedure and a simulated alert, lowering rank-one recall and MRR. Hybrid remains the default. [Evaluation results and per-query ranks](reports/local_evaluation.json) · [Validation report](VALIDATION_REPORT.md)

## Project map

| Area | Location |
| --- | --- |
| Architecture and design | [Architecture](ARCHITECTURE.md), [Data model](DATA_MODEL.md), [Decisions](TECHNICAL_DECISIONS.md) |
| Security and verification | [Security](SECURITY.md), [Testing](TESTING.md), [Validation evidence](VALIDATION_REPORT.md) |
| Delivery and operation | [Implementation plan](IMPLEMENTATION_PLAN.md), [Deployment](DEPLOYMENT.md), [Cost and cleanup](COST_AND_CLEANUP.md), [Status](PROJECT_STATUS.md) |
| Pending cloud pilot | [Proposed resource identifiers, approvals and costs](CLOUD_VALIDATION.md) |
| Interview preparation | [Interview guide](INTERVIEW_GUIDE.md) |
| Implementation | `src/enterprise_rag/`, `app.py`, `deploy/`, `tests/`, `evaluation/` |

All documents, metrics, incidents, assets, retrieval distractors and evaluation labels are original synthetic fixtures. The generator creates demo files on demand. Version control includes the generator, labeled cases and sanitized validation reports. Credentials, runtime configuration, databases, logs and downloaded tools are ignored.
