# Security

Use this project with synthetic sources. Document bodies, structured values, user questions and model responses cross separate trust boundaries.

| Boundary | Enforcement |
| --- | --- |
| Inventory publication | Portable path validation, symlink/junction rejection, byte limits, strict manifests, S3 expected-owner checks and rejection of older relay generations |
| Source parsing | Input shape and type checks, duplicate-key detection, parser error quarantine, whole-document inspection before chunking |
| Retrieved evidence | Instruction-like text screening, topical matching, enforcement of sensitive scope terms, service filters and verification of active cloud chunk IDs |
| Tool orchestration | Fixed document and analytics tools, typed arguments, at most two logical tool calls, shared deadline, and no model tool access |
| SQL | Finite parameterized templates, exact statement validation, allowlisted SQLite authorization, read-only connections and Unity Catalog SELECT grants |
| Generation | Evidence provided as data, strict JSON schema, citation IDs resolved against runtime evidence, and verified exact sentences or result text |
| Runtime logging | Redacted event names, sizes, durations, status and model token totals. Questions, excerpts, typed parameters and credentials are excluded from project logs and trace payloads. |
| Interface | Source excerpts and questions render as plain text. App authorization uses workspace identity and project-scoped resource grants. |

For Databricks, grant the serving identity only warehouse `CAN USE`, index `SELECT`, model endpoint `CAN QUERY` if configured, and `USE CATALOG`, `USE SCHEMA` plus `SELECT` on the three operational views and `gold_verified_chunks`. Keep ingestion writes, Bronze access, raw storage reads and sync actions with an operator identity. Review inherited privileges as well as direct grants. [AI Search permissions](https://docs.databricks.com/aws/en/ai-search/query-ai-search) · [Databricks Apps authorization](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth)

Use OAuth user-to-machine credentials for development and app-managed identity for deployment. AWS relay access uses temporary console-login credentials and a prefix-limited policy. A dedicated origin owns each source snapshot. The Databricks pilot may read only the approved project objects and platform dependencies. Keep retail resources and permissions outside its scope. [Databricks OAuth](https://docs.databricks.com/aws/en/dev-tools/auth/oauth-u2m) · [Boto3 credential providers](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html)

## Residual risk

- Pattern-based instruction screening can miss obfuscated or indirect instructions and can quarantine legitimate documentation. A trusted publisher could still publish inaccurate or harmful claims. Citation verification checks bytes and lineage, while topical matching uses lexical heuristics.
- Term-matching rankers have limited handling of simulation qualifiers and negation. The challenge corpus shows real and rehearsal documents can rank incorrectly. Keep the synthetic data boundary and review these cases before enabling the optional proximity reranker.
- App users share the app identity’s synthetic dataset. Using this design with restricted data would require user-specific identity propagation and an access check before context or excerpts are displayed.
- Model Serving receives the question and eligible excerpts. AWS, Databricks and environment-level logging policies require a deployment review before handling sensitive data.
- Deadlines bound orchestration, SQLite work and provider calls. Local vectorization, auth refresh and external request internals can temporarily overrun a deadline. A failed cloud response can leave cancelling compute in progress.
- File parsing runs in the ingestion process. Treat it as a trusted-publisher, bounded pilot. Internet-uploaded documents would require process isolation, memory limits, and a richer file security review.
- Tombstones withdraw content from search. Retention, Delta history, archived bytes and any S3 object versions require separate deletion and retention procedures.
