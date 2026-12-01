# Project status

Updated 2 December 2026 for v1.0.0. The Windows demo and local publication review are ready. The scoped cloud workload awaits approval and identity checks.

| Phase | Status |
| --- | --- |
| 0 · Discovery | Databricks metadata reads passed. The Accounts API provided no tier. The AWS default key is rejected and the named console session has expired. |
| 1 · Scaffold | Python package, lockfile, generated fixtures, test structure and offline CI workflow in place. |
| 2 · Ingestion | SQLite lifecycle, local Spark SQL smoke and a real delta-rs CDF probe passed. The Windows Spark writer requires Hadoop native helpers. Unity Catalog publication still needs live validation. |
| 3 · Retrieval | Ranked results available for the 13-query baseline and 12-query challenge. The optional proximity reranker lowered challenge MRR@4. Live AI Search sync remains pending. |
| 4 · Application | Document, analytics and combined answers, stable citations, tool budget and abstention tested locally. |
| 5 · Evaluation | 71 offline tests and the 32-case answer regression passed. The evaluation produced 32 local MLflow traces. |
| 6 · Interface and deployment | Streamlit interaction and HTTP startup tested on Windows. Databricks Apps configuration prepared. |
| 7 · Live execution | Eight read-only Databricks API tests passed. Workload tests for hosted composition, Spark/Delta lifecycle, tracing and index sync are ready to run after approval. |
| 8 · Review | Architecture, safety boundaries, package dependencies and release tests reviewed and fixed. Hosted CI, independent review and cloud sign-off are outstanding. |

## Remaining acceptance checks

- Confirm the edition in the configured workspace's browser and authorize the exact [cloud scope](CLOUD_VALIDATION.md). Provisioning remains gated by explicit approval.
- Refresh the existing named AWS profile with `aws login --profile` and verify the approved non-retail bucket and prefix. Keep the default profile separate. [Exact commands](DEPLOYMENT.md)
- Run the real snapshot lifecycle, CDF and AI Search sync tests. Validate serving identity grants, optional model inference, and Apps deployment.
- Execute hosted CI after publishing the repository with authorization. See the recorded local evidence in [Validation report](VALIDATION_REPORT.md).

## Local GitHub publication review

Review the staged changes before the first commit. The intended GitHub destination is `sj-maiti/enterprise-agentic-rag`. Runtime state, cloud identifiers, account files, caches, downloaded tools and credentials stay outside the publication candidate. Hosted CI and the GitHub release await publication approval.

```powershell
git status --short --untracked-files=all
git ls-files --cached --others --exclude-standard
git diff --cached --check
```
