# Data model

Local storage implements the model in SQLite. Databricks creates equivalent Delta tables and Unity Catalog views within a single project schema. Underlying table types use portable strings for source timestamps and UTC ISO 8601 values in ingestion metadata.

```mermaid
erDiagram
    BRONZE_OBJECTS ||--o{ SILVER_REVISIONS : archives
    BRONZE_RUNS ||--o{ SILVER_REVISIONS : observes
    SILVER_REVISIONS ||--o{ GOLD_CHUNKS : projects
    SILVER_REVISIONS ||--o{ GOLD_OPERATIONAL : projects
    SILVER_REVISIONS ||--o{ SILVER_QUARANTINE : filters
```

| Asset | Identity | Contents |
| --- | --- | --- |
| `bronze_objects` | SHA-256 of raw bytes | Deduplicated source bytes and first-seen timestamp |
| `bronze_runs` | Run ID | Ingestion timestamp, counts, status, source fingerprint and relay publication time in cloud |
| `silver_revisions` | Source ID and revision number | Relative path, content hash, source modification time, ingestion time, parser/chunk configuration, type, status and parsed data |
| `silver_quarantine` | Source ID and revision number | Parse or screening reason code and lineage metadata |
| `gold_chunks` | Hash of source ID, revision and ordinal | Text, one-based page, zero-based ordinal, service and source revision |
| `gold_verified_chunks` | Current chunk ID | Cloud view checking that the corresponding Silver revision is still active |
| `gold_incidents` | Incident ID | Service, severity, downtime minutes, ISO day and source revision |
| `gold_metrics` | Metric ID | Service, observed latency, request count, ISO day and source revision |
| `gold_assets` | Asset ID | Service, owner, environment and source revision |

The source ID hashes the case-sensitive relative path within the bound feed. Renaming a file creates a new source and tombstones the old one. Repeating an unchanged or already quarantined object creates an audit event without a new revision. Exact bytes at different paths reuse the Bronze object and keep separate source records. Retrieval collapses duplicate text among returned chunks.

A valid source update creates a new revision and withdraws earlier chunks and records from Gold. A malformed or instruction-like update quarantines the new revision and withdraws the previous active copy. A deletion appends a tombstone after a successful complete inventory. An intentionally empty inventory requires an explicit ingestion or staging flag.

The cloud audit binds the execution key to the staged object inventory, parser revision and chunk settings. This allows a repair to validate its original source and prevents a different older generation from rolling the active state back.

PDFs preserve page boundaries and require extractable text. The document parser normalizes whitespace. For tabular files, Gold derives only from the three exact synthetic table paths and enforces schema, IDs, data types and allowed service values. Other CSV and JSON files are treated as documents.

Databricks sets `delta.enableChangeDataFeed` on `gold_chunks`. Gold merges emit row insertions and removals when revision-specific chunk IDs change. Bronze and Silver history persist after Gold withdrawal and remain available to authorized operators.
