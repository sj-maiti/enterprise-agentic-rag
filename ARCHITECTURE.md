# Architecture

The project answers operational questions about a fictional enterprise. One bounded workflow routes to approved analytics, document retrieval, or both, then verifies evidence before returning an answer.

```mermaid
flowchart LR
    F[Synthetic source snapshot]
    S[Amazon S3]
    V[Unity Catalog volume]
    I[Validation, parsing and change detection]
    B[Bronze object archive and audit]
    D[Silver document revisions and quarantine]
    G[Gold active chunks and operational views]
    X[Local latent semantic index or Databricks AI Search]
    U[Streamlit or CLI]
    A[Bounded routing and evidence verification]
    M[Extractive composer or model serving]
    T[Redacted MLflow spans and evaluation]
    F --> I
    F --> S --> V --> I
    I --> B
    I --> D --> G --> X
    U --> A
    G --> A
    X --> A
    A --> M
    M --> A
    A --> U
    A --> T
```

SQLite implements the local lakehouse contracts in one transaction. Databricks uses Unity Catalog Delta tables and Spark on serverless compute. The cloud path supports an IAM-backed external volume or an authenticated client relay into a managed volume. The relay publishes immutable, content-verified generations from one upstream owner and the job rejects older generation timestamps. The index and serving views share one project namespace.

SQLite is the source for local query and index snapshots. For cloud retrieval, a triggered standard Delta Sync index consumes CDF from the active chunk table. The serving path verifies returned chunk IDs against active Gold records before using index results, so removed or superseded chunks cannot provide evidence during index catch-up.

The application accepts a closed set of typed analytics requests. The tool compiles and validates a canonical parameterized SELECT, then executes through a read-only database identity. The optional model receives collected evidence and cannot call tools. The response reports whether a provider answer passed citation verification or an extractive fallback was used.
