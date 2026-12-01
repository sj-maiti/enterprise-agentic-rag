# Cost and cleanup

The local demo runs on the laptop and has no cloud infrastructure cost. The documented Databricks Free Edition has fair-use quotas and no SLA. Use synthetic data, a small or paused SQL warehouse, one standard search unit, triggered sync after changes and an app only during a demo. Paid Databricks workspaces can charge for those same workloads. [Free Edition limits](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations)

The verified Mumbai rate estimate, exact proposed Databricks names and spending scope are in the [Cloud validation approval plan](CLOUD_VALIDATION.md). Keep the pre-existing retail objects and grants outside the cleanup list.

S3 can charge for object storage, listing, reads, writes and transfer. For a relay snapshot with 13 objects fitting one listing page, the nominal AWS API usage is two LIST requests and 13 GET requests, before retries. Uploading the dataset adds PUT requests and storage. Check the chosen region and actual credits in the billing console. [Amazon S3 pricing](https://aws.amazon.com/s3/pricing/)

| Resource | Usage control | Cleanup |
| --- | --- | --- |
| Local app and MLflow | Loopback only, run for demos | Stop both processes. Keep or delete the generated source directory, SQLite state and local traces. |
| S3 demo prefix | Existing authorized bucket and isolated prefix | Remove only the project’s objects. If versioning is on, remove its versions and delete markers as approved. |
| Databricks Apps | Stop when idle | Stop then remove the project app and its workspace source folder if dedicated. |
| AI Search | Standard endpoint and triggered sync | Delete the project index. Delete the endpoint only when it was created for this project and has no other indexes. |
| Jobs and volumes | One job with max concurrency one and bounded synthetic data | Stop active jobs, delete the project job, remove staged generations and wheel, then drop the dedicated volume and schema. |
| Warehouse and model | Existing shared resources | Confirm which resource is safe to stop with its owner. Keep shared resources. |
| Networking and IAM | Existing workspace and temporary credentials | Revoke project-specific grants and remove dedicated IAM config only if this project created it. |

Inspect names and paths before deleting anything. Delete the index before dropping its source table. Managed data can persist in retention even after tables are dropped. Scope deletion to the project schema and use explicit object names rather than a recursive operation over a shared prefix.

For resources deployed solely for this project, run the applicable commands from the authenticated operator shell after confirming the names and dependencies.

```powershell
databricks apps stop $appName
databricks apps delete $appName
databricks vector-search-indexes delete-index $index
databricks vector-search-endpoints delete-endpoint $endpoint
databricks jobs delete $job.job_id
databricks volumes delete "$catalog.$schema.landing"
```

In Catalog Explorer, review the remaining objects under the dedicated schema, drop the project views and Delta tables, then remove the empty schema. Delete the dedicated app and job source workspace files after confirming the paths. On AWS, inspect the dedicated prefix and use `aws s3api delete-object --bucket $bucket --key $key --version-id $version` for an approved explicit version. For an unversioned bucket, omit `--version-id`.

Use `databricks schemas delete "$catalog.$schema"` after the schema is empty. To view pilot S3 key counts without printing object or account information, run `aws s3api list-objects-v2 --bucket $bucket --prefix $prefix --expected-bucket-owner $env:RAG_S3_EXPECTED_OWNER --query KeyCount --output text`. The exact delete commands should use that same owner constraint and the inspected project keys.
