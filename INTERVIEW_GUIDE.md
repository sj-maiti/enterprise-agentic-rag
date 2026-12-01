# Interview guide

## Demo sequence

1. Run the Streamlit app and select the combined question. Show the incident snapshot, replay runbook, document revision and query diagnostics.
2. Add a synthetic runbook, change the replay procedure and delete the PDF. Show the ingest counters, rerun the same inventory and inspect the ledger. Ask about the updated concept and confirm that the removed source no longer supplies citations.
3. Run the evaluation. Explain how a rank-1 result differs from a hit at rank 4 and how abstention and citations are measured.
4. Show the authenticated Databricks capability results. Identify which application and data paths have been validated locally and which live workload checks remain.

## Architecture discussion

| Interview question | Discussion points |
| --- | --- |
| Why append to Silver? | A revision is a reproducible link from raw bytes to an answer. Upserts alone lose history. A latest-valid projection limits application exposure. |
| How does a deletion reach the answer? | An authoritative snapshot omits the source. Ingestion writes a tombstone and removes its revision-specific chunk IDs. CDF informs Delta Sync. The verified view stops stale index hits from supplying evidence. |
| Why choose full inventories? | Small inputs make reconciliation predictable across filesystems. Object event processing or Auto Loader would improve scale, but deletes still need tombstones and replay semantics. |
| What happens during a partial cloud write? | Raw bytes commit before Silver. A job repair with the same run and source recovers publication. The verified view masks older Gold revisions until reconciliation. One saved job serializes writes. |
| Why use two retrieval strategies? | The local vector baseline uses low-dimensional term associations. BM25 emphasizes exact operational IDs and vocabulary. Reciprocal rank fusion combines ranks without assuming scores share a scale. |
| How would you evaluate a reranker? | Use identical candidates and labeled queries. The small baseline tied. On the harder set, the proximity reranker promoted drill and decommission distractors and reduced MRR@4. Retain the default while investigating a relevance model that understands context and negation. |
| Why use an exact SQL validator? | This corpus supports five operations. Typed arguments and canonical templates provide a smaller authority boundary than accepting arbitrary model SQL. A semantic layer can add reviewed metrics later. |
| How could prompt injection still matter? | An attacker may smuggle plausible false text or instructions past keyword checks. The model has no tool authority, but a legitimate-looking malicious sentence can still influence which evidence gets cited. |
| Why permit extractive answers? | They are reproducible and support exact citation checks. The answer may be less fluent. Free-form synthesis would need claim support verification and a richer evaluation rubric. |
| Why have a managed-volume relay? | An IAM-backed Unity Catalog external volume is preferable when supported. The relay publishes a verified immutable snapshot with two separate short-lived identities and no AWS credentials in Databricks. |

## Failure diagnosis

- **Question abstained despite a runbook.** Verify the source revision is active, check service metadata and terms, then compare semantic and hybrid rankings. Inspect the relevance gate before changing thresholds.
- **SQL question returns no evidence.** Check route coverage, valid filters, data freshness and the source revision separately. An empty count with known source evidence is zero. An unavailable source version is missing evidence.
- **Index returns stale or missing hits.** Inspect CDF output, sync status, source table grants and model endpoint permissions. Compare returned IDs with the Gold verification view and trigger a sync after correcting the issue.
- **Workspace call times out.** Check whether the existing warehouse is stopped or Free Edition quota was reached. Review cancellation and request telemetry before retrying.
- **Relay snapshot fails validation.** A suffix, size, timestamp, ETag, key set or fingerprint changed. Reload a complete stable generation and rerun with a new publication path.

For production, explain how per-user authorization, externally enforced quotas, isolated parsing, document and data retention, index freshness monitoring, and a larger independently labeled evaluation set would change the design.
