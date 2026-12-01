# Validation report

Release review ran on 2 December 2026 in the Windows workspace. The application uses Python 3.12.10, uv 0.8.17, Databricks CLI 1.7.0 and AWS CLI 2.42.5. The previous local lifecycle remains reproducible and its measured outputs are preserved. [SQLite lifecycle evidence](reports/local_lifecycle.json)

## Architecture and security findings

| Finding | Resolution and verification |
| --- | --- |
| Nearby runbooks produced confident citations for unsupported scopes | Reproduced four bad answers involving private keys, database certificates, wireless transmitters and bypassing a cache prerequisite. Tightened typed scope matching and abstention. All four now have regression cases. |
| An older staged generation could withdraw newer evidence | New relay manifests bind a UTC publication time and object fingerprints. The job rejects older relay generations and binds repairs to the input and parser settings. Offline contracts cover ordering and manifest integrity. |
| Index and SQL configuration could point to separate schemas | Application and index creation validate a shared namespace. A release contract rejects cross-schema settings. |
| Successful extraction could mask failed hosted generation | CLI, UI and trace diagnostics record composition status. Mocked provider contracts verify accepted and rejected output. The new live gate requires accepted model composition and provider token usage. |
| The configured AWS login provider lacked its Python dependency | Added Boto3’s CRT extra and verified the installed dependency and wheel metadata. The underlying browser session still needs refresh. |
| Retrieval reporting hid rank differences and overstated Recall@1 for multiple labels | Added per-query orders, correct per-document Recall@1 and nDCG, and robust handling of unevaluated metrics. |

The local-to-cloud trust boundary still depends on least-privilege Unity Catalog grants and a verified current snapshot. Automated source screening and extractive citation checks cannot substitute for reviewing factual applicability. The coverage and advisory checks describe the tested code and published advisories at execution time. [Security controls](SECURITY.md)

## Local execution

The final offline suite passed **71 tests** in 51.37 seconds with **78% package line coverage**. The CLI passed as a subprocess integration test. Its lines are outside the coverage figure because subprocess instrumentation timed out on this Windows environment. One upstream SQLAlchemy deprecation warning appeared during the MLflow trace test. The Streamlit interaction, loopback health endpoint and HTML page passed.

The 32-case answer regression passed. It checks route, expected fragments, exact source references, extractive grounding, abstention and adversarial rejection. The local MLflow store persisted 32 traces and one metrics run. Measured median workflow latency was 46.71 ms and p95 was 68.31 ms with local tracing. This benchmark used the extractive composer. [Evaluation output](reports/local_evaluation.json)

The original ranking slice contains 13 document-bearing questions over ten active documents. All three methods produced the same full result order for all 13. Ten queries applied service filters and the latent projection retained up to nine components for ten chunks. The strategies share tokenization and most of these questions use exact runbook vocabulary. These conditions explain the observed agreement.

The expanded slice adds ten difficult distractors and 12 retrieval-only questions. All three methods had the same entire returned order for seven questions. Semantic and hybrid changed some rankings while tying on summary quality. The proximity reranker promoted the decommission policy over the capacity runbook and a simulated alert over the real Beacon procedure. Hybrid remains the default.

| Expanded corpus | Recall@4 | Recall@1 | MRR@4 | nDCG@4 |
| --- | ---: | ---: | ---: | ---: |
| Latent semantic | 1.000 | 0.667 | 0.854 | 0.881 |
| Hybrid fusion | 1.000 | 0.667 | 0.854 | 0.881 |
| Fusion plus proximity reranker | 1.000 | 0.458 | 0.729 | 0.800 |

The local delta-rs execution used the project’s real chunk IDs and a persisted Delta table. The changed generation emitted exactly two inserts and two deletes. It kept ten active chunks and an unchanged rerun emitted zero row changes. [Delta CDF output](reports/delta_rs_validation.json)

The local Apache Spark 4.0.5 SQL smoke passed with a checksum-verified portable OpenJDK 17. Spark's Delta write then failed when Hadoop required Windows `winutils.exe` and `HADOOP_HOME`. Delta storage behavior is verified by the delta-rs run above. The Spark writer and Unity Catalog job remain live validation gates.

## Authenticated cloud metadata and outstanding workload

| Surface | Observed result |
| --- | --- |
| Databricks workspace identity | OAuth current-user and eight authenticated metadata checks passed |
| Databricks edition | The documented Accounts get-workspace endpoint returned HTTP 400 and provided no tier label. Workspace limits and resource shapes alone leave the edition unconfirmed. |
| Databricks preflight | Managed target catalog available. Proposed schema, Apps and Search names returned 404. The named job was absent. One existing 2X-Small serverless warehouse was stopped. Both candidate public model endpoints reported ready. |
| AWS default | Shared credentials file supplied a long-term key. STS returned `InvalidClientTokenId`. This response leaves the exact reason for rejection undetermined. |
| AWS named console session | CLI requested interactive login, and the cached session expiry was in the past. No IAM Identity Center setup is required for this profile. |
| Databricks workload | Serverless Spark publication in Unity Catalog, the S3 relay, AI Search sync, Databricks Model Serving, and Apps deployment await explicit approval and the required identity checks. |

Cloud activity in this review consisted of metadata and identity calls. The planned resources, costs and cleanup are recorded before provisioning. The cloud tests skip hosted execution until their specific flags are set. [Cloud plan](CLOUD_VALIDATION.md) · [Authentication and execution commands](DEPLOYMENT.md)

## Public release checks

The repository is prepared for local publication review. GitHub publication and hosted CI execution await authorization. Provider and account identifiers are kept in local operator state. Ruff, the release wheel and dependency compatibility checks passed. Gitleaks scanned the non-ignored source files with zero findings. PyPA pip-audit found zero reported advisories across 118 locked registry package pins. [Test summary](reports/test_summary.json)
