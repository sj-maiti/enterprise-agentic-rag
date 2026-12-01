# Cloud validation approval plan

The approval boundary covers one synthetic Northstar validation run. Keep the retail lakehouse out of the data path. The plan uses a new dedicated schema, a new job and separate index and app names. Shared dependencies are limited to the approved serverless warehouse and public model endpoints. Their configuration and lifecycle stay with their owners.

## Proposed resource identifiers

| Resource | Identifier or selection | Changes and cleanup |
| --- | --- | --- |
| Unity Catalog | Existing managed catalog `workspace` | Create only the dedicated `workspace.enterprise_rag_validation` schema. Drop that schema after removing the verified project objects. |
| Delta and landing | `workspace.enterprise_rag_validation.landing` and the tables/views in [Data model](DATA_MODEL.md) | Stage synthetic files and publish Delta tables with CDF. Delete exact landing objects and project views/tables. |
| Serverless Jobs | `enterprise_rag_validation-publish` | Create one saved job with max concurrency one, no schedule and a 15-minute timeout. Record its generated ID and the run IDs privately. Wait for job completion then delete the project job. |
| Workspace files | A new `enterprise-rag-validation` directory under the operator's own workspace home | Upload the project wheel and job/app source only. Remove the exact files and dedicated directory after validation. |
| AI Search | Standard endpoint `enterprise-rag-validation` and triggered index `workspace.enterprise_rag_validation.knowledge_index` | Initial index, one changed sync and one idempotent replay. Delete the index followed by its dedicated endpoint. |
| Serving | Existing `databricks-qwen3-embedding-0-6b` and `databricks-meta-llama-3-1-8b-instruct` | Use the existing endpoints for small synthetic queries. If the app needs a query grant, scope it to its project principal. Revoke only that grant during cleanup. |
| SQL warehouse | The existing serverless 2X-Small warehouse, stopped at discovery | Capture its ID privately. SQL requests may wake it. Cleanup leaves it under the owner's existing policy. |
| Databricks App | `enterprise-rag-validation` | Deploy one project app with a dedicated identity and SELECT, warehouse and model permissions. Stop and delete the app, then remove any remaining project-specific grants. |
| MLflow | Local SQLite tracking for the first cloud pass. Optional dedicated workspace experiment named `enterprise-rag-validation` under the operator's home. | Prove cloud execution with redacted spans locally. The optional remote experiment requires approval and its own cleanup. |
| S3 | Existing authorized non-retail Standard bucket in `ap-south-1` and exact prefix `enterprise-agentic-rag-validation/2026-12-02/` | Bucket name and owner are pending confirmation. Stage synthetic fixtures under that prefix only. Clean up with explicit keys and approved version IDs. |

Read-only preflight confirmed the managed catalog and the ready public model names. The proposed schema, endpoint and app returned HTTP 404 and the named job was absent from the job listing. Recheck names before any create. Capture actual job, run, warehouse, app, source and bucket identifiers in ignored local state. Confirm the warehouse is eligible for shared project usage. If it belongs to the retail workload, keep its startup and permissions outside this pilot.

## Estimated cost and approval scope

- Databricks Free Edition is expected to cost **US$0** within its documented fair-use quotas. The account tier must be verified separately. The proposed workload does not apply to a trial, premium or enterprise workspace without a separate budget and approval. [Free Edition limits](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations)
- For S3 Standard in Mumbai, the published first-tier rates used here are **US$0.025 per GB-month**, **US$0.005 per 1,000 PUT/LIST-class requests**, and **US$0.0004 per 1,000 GET-class requests**. Estimate **under US$0.01** for up to 1 MiB, 100 requests in each request tier and one day of retention, subject to transfer, taxes and any bucket-specific paid features. Request a separate **US$0.05** AWS allowance for the pilot. This is an estimate and an authorization boundary. [AWS regional price file](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current/ap-south-1/index.json) · [Amazon S3 pricing](https://aws.amazon.com/s3/pricing/)
- Stop before provisioning if the tier, S3 bucket ownership, retail separation, or cost treatment is unclear. The initial scope excludes bucket creation, new IAM roles, external location changes, retail object or privilege edits, and GitHub publication.

## Execution and evidence

1. Confirm the configured workspace edition and grant approval for the resources above. For AWS, refresh the named console session, verify STS and supply the approved bucket name through the local shell. See [Deployment](DEPLOYMENT.md).
2. Stage the initial synthetic snapshot from the approved S3 prefix through the managed-volume relay. The Databricks-only slice can use a local dataset upload if AWS approval is still pending. Record which path actually ran.
3. Run Spark and verify the initial Bronze, Silver, Gold and CDF state. Build the triggered index. Verify plain SQL and real model composition separately. Record the exact UI route, citation, and compose outcome.
4. Stage the changed snapshot, publish it, and verify the old evidence is excluded by the active-chunk check. Trigger sync and verify CDF inserts/deletes, the added citation, the new version and the deleted-source abstention. Repeat the changed snapshot to check idempotency.
5. Run the app as an intended user, verify project-only grants, record MLflow traces, then follow the exact project-only [cleanup sequence](COST_AND_CLEANUP.md). Retain sanitized results in the repository.
