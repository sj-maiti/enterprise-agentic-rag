# Deployment

The local application is the quickest verified demo. The cloud configuration targets Databricks Free Edition, using one existing serverless SQL warehouse, a managed volume and a standard triggered AI Search index. Confirm the workspace is Free Edition and that the intended resources fit its quota before provisioning. [Free Edition limits](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations)

Use the named resources, costs, and approval scope in [Cloud validation approval plan](CLOUD_VALIDATION.md) for this workspace. The commands below are operating instructions for after approval.

## Databricks authentication and source landing

The workspace inventory matches several Free Edition limits. The documented Accounts get-workspace request returned HTTP 400 without an edition field. Open the workspace configured by your existing profile and confirm the page or account explicitly identifies **Free Edition**. A workspace on a free trial or showing billing usage requires a separate cost review.

```powershell
$profiles = (databricks auth profiles -o json | Out-String | ConvertFrom-Json).profiles
$active = @($profiles | Where-Object valid)
if ($active.Count -ne 1) { throw 'Select the intended Databricks workspace profile explicitly.' }
$env:DATABRICKS_CONFIG_PROFILE = $active[0].name
Start-Process $active[0].host
```

If the browser requires a new OAuth login, use the following.

```powershell
uv sync --locked --all-extras
$workspaceHost = Read-Host 'Databricks workspace URL'
databricks auth login --host $workspaceHost --profile rag-demo
$env:DATABRICKS_CONFIG_PROFILE = 'rag-demo'
uv run --no-sync pytest -m cloud --live-readonly
```

In Catalog Explorer, choose a managed catalog where the operator can create a schema. Use a dedicated schema and volume to keep permissions and cleanup scoped. Leave the catalog, schema and profiles in your shell or ignored `.env` file.

```powershell
$catalog = 'workspace'
$schema = 'enterprise_rag_validation'
$volume = "/Volumes/$catalog/$schema/landing"
databricks schemas create $schema $catalog
databricks volumes create $catalog $schema landing MANAGED
uv run --no-sync python deploy/validation_snapshots.py --out .state/validation-snapshots
$staged = uv run --no-sync enterprise-rag stage-volume --source .state/validation-snapshots/initial --volume $volume | Out-String | ConvertFrom-Json
```

The relay writes files into a fresh generation and commits the hashes and UTC publication time last. The job consumes completed generations in ascending publication order and rejects rollback to an older generation. Treat publication directories as immutable and publish from one host with a synchronized clock. Restage any legacy relay generation that has only the object hash map. Native volumes require the operator to provide the current authoritative snapshot. [Unity Catalog volume access](https://docs.databricks.com/aws/en/volumes/volume-files)

### AWS path

Use the existing named AWS console-login profile. The default profile resolves a rejected long-term key pair from the shared credentials file. The named profile resolves an expired `aws login` session and requires browser reauthentication. The commands below select the configured console-login profile without printing its login-session identifier or modifying the default profile. Choose the intended identity in the browser. [AWS CLI console login](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html) · [AWS CLI credential troubleshooting](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in-troubleshoot.html)

```powershell
$loginProfiles = @(aws configure list-profiles | Where-Object {
    $_ -ne 'default' -and [bool](aws configure get login_session --profile $_ 2>$null)
})
if ($loginProfiles.Count -ne 1) { throw 'Select the intended console-login profile explicitly.' }
$env:AWS_PROFILE = $loginProfiles[0]
aws login --profile $env:AWS_PROFILE
if ($LASTEXITCODE -ne 0) { throw 'Browser login did not complete.' }
aws sts get-caller-identity --profile $env:AWS_PROFILE --query 'length(Arn) > `0`' --output text
if ($LASTEXITCODE -ne 0) { throw 'AWS CLI identity verification failed.' }
uv run --locked --extra cloud python -c "import boto3; boto3.client('sts').get_caller_identity(); print('Boto3 identity verified')"
```

Use `aws login --profile $env:AWS_PROFILE --remote` if the browser callback is blocked. Run from a clean shell without AWS access-key environment overrides. The Python cloud extra installs Boto3's CRT support for the console-login provider. Keep the default profile and existing retail configuration separate. [Boto3 console credentials](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html#login-with-console-credentials)

After the bucket and prefix are approved, use the same profile for the relay.

```powershell
$bucket = Read-Host 'Existing demo bucket'
$prefix = 'enterprise-agentic-rag-validation/2026-12-02/'
$env:RAG_S3_EXPECTED_OWNER = aws sts get-caller-identity --profile $env:AWS_PROFILE --query Account --output text
if ($LASTEXITCODE -ne 0 -or $env:RAG_S3_EXPECTED_OWNER -notmatch '^[0-9]{12}$') { throw 'Confirm the approved bucket owner locally.' }
$env:RAG_S3_TEST_BUCKET = $bucket
$env:RAG_S3_TEST_PREFIX = $prefix
$keyCount = aws s3api list-objects-v2 --bucket $bucket --prefix $prefix --expected-bucket-owner $env:RAG_S3_EXPECTED_OWNER --query KeyCount --output text
if ($LASTEXITCODE -ne 0) { throw 'Bucket, owner or prefix check failed.' }
# For a first seed, approve PUT access and confirm the prefix is empty.
if ($keyCount -ne '0') { throw 'Inspect the existing prefix before seeding.' }
$initialSnapshot = (Resolve-Path .state/validation-snapshots/initial).Path
foreach ($file in Get-ChildItem -LiteralPath $initialSnapshot -Recurse -File) {
    $relativePath = $file.FullName.Substring($initialSnapshot.Length + 1).Replace('\', '/')
    aws s3api put-object --bucket $bucket --key "$prefix$relativePath" --expected-bucket-owner $env:RAG_S3_EXPECTED_OWNER --body $file.FullName --query 'ETag != `null`' --output text
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic object upload failed.' }
}
$staged = uv run --no-sync enterprise-rag stage-volume --s3-bucket $bucket --s3-prefix $prefix --volume $volume | Out-String | ConvertFrom-Json
uv run --no-sync pytest -m cloud --live-s3
```

This owner check assumes a bucket in the authenticated AWS account. If the approved prefix already contains the verified initial snapshot, run only the relay and test commands. Adapt [the example policy](deploy/s3-relay-policy.example.json) for prefix-scoped List and Get. The relay checks the expected owner, reads conditional on ETags, rescans the inventory and uploads through Databricks unified authentication. [Boto3 authentication](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html)

For direct S3 access in a workspace that supports it, create a scoped IAM role, Unity Catalog storage credential and external location. Create an external volume over the dataset prefix. Use that `/Volumes/…` path in the job with `--native-volume`, and keep the upstream prefix stable for each run. The availability of external location APIs does not prove permission or eligibility to link a particular bucket. [S3 external locations](https://docs.databricks.com/aws/en/connect/unity-catalog/cloud-storage/s3)

## Publish Delta tables

```powershell
uv build --wheel
$wheelFile = Get-ChildItem dist/enterprise_agentic_rag-*.whl | Sort-Object LastWriteTime -Descending | Select-Object -First 1
databricks fs cp $wheelFile.FullName "dbfs:$volume/$($wheelFile.Name)"
$workspaceDir = Read-Host 'Project directory under /Users in workspace storage'
databricks workspace mkdirs $workspaceDir
databricks workspace import "$workspaceDir/run_ingestion.py" --file deploy/run_ingestion.py --format RAW
uv run --no-sync python deploy/configure_job.py --catalog $catalog --schema $schema --source $staged.snapshot_path --wheel "$volume/$($wheelFile.Name)" --script "/Workspace$workspaceDir/run_ingestion.py" --source-key synthetic-demo --out .state/job.json
$job = databricks jobs create --json '@.state/job.json' -o json | Out-String | ConvertFrom-Json
databricks jobs run-now $job.job_id
```

The saved job serializes publications and uses serverless environment 4 with Python 3.12. The runtime resolves the wheel’s dependencies. Use a supported environment with the same Python minor version and validate dependency resolution at deployment. Direct S3 external volumes substitute the external path and the native-volume job option. [Serverless environments](https://docs.databricks.com/aws/en/release-notes/serverless/environment-version/four)

For a new publication, prepare the next complete generation and pass its path as the saved job’s `source` parameter. The Jobs UI supports entering that value and inspecting task output. Compare Bronze counts, Silver revisions and Gold chunks. Confirm CDF inserts and deletes in the SQL editor using `table_changes` and a version range from `DESCRIBE HISTORY`. If a run fails after Silver publication, repair with its original snapshot before advancing. [Delta Change Data Feed](https://docs.databricks.com/aws/en/delta/delta-change-data-feed)

## Build and query the index

Find the available standard endpoint and serving models using the workspace inventory or CLI. Reuse a compatible endpoint where authorized. If capacity is available and you have authorization to provision, create one standard endpoint. Use a ready embedding model supported by the selected endpoint. `databricks-qwen3-embedding-0-6b` is a candidate discovered in this workspace. Confirm permissions before using it. [AI Search index configuration](https://docs.databricks.com/aws/en/ai-search/create-ai-search)

```powershell
$endpoint = 'enterprise-rag-validation'
# Run this command only when creating the approved project endpoint.
databricks vector-search-endpoints create-endpoint $endpoint STANDARD
$index = "$catalog.$schema.knowledge_index"
$embedding = 'databricks-qwen3-embedding-0-6b'
uv run --no-sync enterprise-rag create-index --endpoint $endpoint --index $index --catalog $catalog --schema $schema --embedding $embedding
databricks vector-search-indexes get-index $index
```

Wait for the initial index build. After each changed publication, trigger and wait for synchronization. Once the index is ready, configure the query client and run the deployed test suite.

```powershell
uv run --no-sync enterprise-rag sync-index --index $index
$env:RAG_MODE = 'cloud'
$env:RAG_INDEX_NAME = $index
$env:RAG_WAREHOUSE_ID = Read-Host 'Approved non-retail serverless warehouse ID'
$env:RAG_TIMEOUT_SECONDS = '45'
# Optional. Choose a ready compatible chat endpoint from the workspace inventory.
# $env:RAG_MODEL_ENDPOINT = 'databricks-meta-llama-3-1-8b-instruct'
uv run --no-sync pytest -m cloud --live-e2e
uv run --no-sync pytest -m cloud --live-lifecycle initial
uv run --no-sync streamlit run app.py --server.address 127.0.0.1
```

For the real Model Serving test, set `$env:RAG_MODEL_ENDPOINT = 'databricks-meta-llama-3-1-8b-instruct'` and run `uv run --no-sync pytest -m cloud --live-model`. The test requires accepted provider composition and reported token usage. After setting the local `MLFLOW_TRACKING_URI` from [Testing](TESTING.md), run `uv run --no-sync pytest -m cloud --live-tracing` for a real cloud query traced to SQLite.

Record the Gold table version with `DESCRIBE HISTORY workspace.enterprise_rag_validation.gold_chunks`. Publish the changed snapshot and check stale evidence before triggering a sync. Wait for the triggered sync pipeline to finish before running the final assertions. Only choose a bounded CDF interval that covers this change.

```powershell
$next = uv run --no-sync enterprise-rag stage-volume --source .state/validation-snapshots/changed --volume $volume | Out-String | ConvertFrom-Json
@{ job_parameters = @{ source = $next.snapshot_path } } | ConvertTo-Json -Depth 3 | Set-Content -Encoding ascii .state/validation-run.json
databricks jobs run-now $job.job_id --json '@.state/validation-run.json'
uv run --no-sync pytest -m cloud --live-lifecycle pre-sync
uv run --no-sync enterprise-rag sync-index --index $index
# After sync completion, use DESCRIBE HISTORY to get the final Delta version.
$env:RAG_CDF_START_VERSION = Read-Host 'First changed Gold version, after the initial publication'
$env:RAG_CDF_END_VERSION = Read-Host 'Final Gold version for the changed publication'
uv run --no-sync pytest -m cloud --live-lifecycle synced
databricks jobs run-now $job.job_id --json '@.state/validation-run.json'
```

The changed run must show one addition, one update, and one deletion. The final rerun must report zero changed sources. Check that the removed PDF is absent from the index and that the answer cites the revised source at version 2. Capture the index and Delta evidence without storing run IDs, bearer tokens or user identifiers in Git.

## Databricks Apps

1. Create the approved project app `enterprise-rag-validation` and grant only the read privileges in [Security](SECURITY.md). In its resources, add the approved non-retail SQL warehouse as `sql-warehouse`, the index as `knowledge-index`, and the optional model endpoint as `answer-model`. Remove the model environment item from the staged YAML if using the extractive composer. If granting app access would change a retail-owned dependency, use the local Streamlit cloud client for this pilot.
2. Stage only `app.py`, `app.yaml`, `pyproject.toml`, `uv.lock`, `README.md`, `.streamlit/` and `src/` in an ignored directory. Exclude the local database, dotenv files, credentials, traces and fixture state. The app configuration derives catalog and schema from the index name by default.
3. Use `databricks workspace import-dir .state/app-source "$workspaceDir/app"` and `databricks apps deploy <app-name> --source-code-path "/Workspace$workspaceDir/app"`. Open the deployment and run a document and combined question while signed in as an intended app user.

```powershell
New-Item -ItemType Directory -Force .state/app-source | Out-Null
Copy-Item -LiteralPath app.py,app.yaml,pyproject.toml,uv.lock,README.md -Destination .state/app-source
Copy-Item -LiteralPath src,.streamlit -Destination .state/app-source -Recurse
```

If Apps quota is exhausted, run the same Streamlit interface locally in cloud mode against the authenticated workspace. Apps and model serving deployment are pending live validation. [Apps dependencies](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/dependencies) · [Apps deployment](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/deploy)
