# Technical decisions

| Decision | Rationale and trade-off |
| --- | --- |
| Python 3.12 and uv | Python 3.12 is installed alongside the host default. Lock environments explicitly for portable Windows and Linux installs. |
| Full source inventories with incremental writes | Content hashes catch changes even with unreliable clocks. Full enumeration costs I/O; partial discovery must abort rather than emit deletes. |
| Append-only Silver revisions | Tombstones and quarantines are auditable. Active Gold state contains only the latest valid revision. |
| Local latent semantic analysis | CPU-only TF-IDF/SVD learns corpus co-occurrence and needs no hosted model or downloaded model weights. Small corpora and unseen terminology limit generalization. |
| BM25 plus reciprocal rank fusion | Exact names and runbook identifiers complement latent vectors. Measure hybrid and an optional proximity-based reranker independently. |
| Standard triggered Delta Sync | Fits the documented Free Edition single-unit AI Search allocation. Trigger after Gold publication and verify freshness at query time. |
| Finite parameterized SQL grammar | The analytics tool only accepts known query shapes and typed bindings, reducing parser and dialect exposure. New metrics require a reviewed template. |
| Extractive local composer and optional cited model output | Local demos and regression tests use deterministic excerpts and labeled values. Cloud paraphrasing trades stronger coverage of natural prose for added inference and validation limits. |
| Separate serving and ingestion identities | The deployed app should hold table SELECT and endpoint query grants. Ingestion operators control source, write and sync permissions. |

Free Edition documents a single small warehouse and a single AI Search endpoint, limited Model Serving, restricted egress and short Apps runtime. Confirm available workspace resources before choosing endpoints. [Databricks Free Edition limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations)

Direct S3 access uses IAM role-backed Unity Catalog storage credentials and an external volume when available. An AWS SDK and Databricks Files API relay avoids workspace use of AWS credentials. [Unity Catalog S3 integration](https://docs.databricks.com/aws/en/connect/unity-catalog/cloud-storage/s3)
