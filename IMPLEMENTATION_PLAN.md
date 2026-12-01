# Implementation plan

| Phase | Deliverable | Exit check |
| --- | --- | --- |
| 0 | Platform inventory, boundary and architecture | Check official limitations and read-only workspace APIs |
| 1 | Package, lockfile, fixtures and CI | Generate fixtures and run quality checks on Windows |
| 2 | Local ingestion and Databricks Delta publication | Added, changed, deleted and quarantined objects exercise versioned ingestion |
| 3 | Latent semantic baseline, hybrid retrieval and Delta Sync | Compare ranked results and verify deletion freshness |
| 4 | Bounded routing, structured analytics and citations | Exercise document, SQL, combined, refusal and abstention paths |
| 5 | Regression evaluation and MLflow | Produce machine-readable reports with measured case results |
| 6 | Streamlit and deployment | Drive Streamlit from its public entry point |
| 7 | Live validation | Distinguish read-only probes, executed cloud tests and steps awaiting resources or authentication |
| 8 | Release review | Review trust boundaries, state transitions and reproducibility, and record remaining gates |

Use project-scoped paths and synthetic data throughout. Keep any workspace mutation opt-in and resource creation dependent on confirmed no-cost capacity or explicit approval. The release evidence must include a reproducible document lifecycle, retrieval comparisons, adversarial checks, real Streamlit execution, and the exact scope of live cloud verification.
