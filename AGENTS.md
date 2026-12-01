# Repository guidance

- Use Python 3.12 and the uv lockfile. Run Ruff, pytest and the deterministic evaluation before reporting results.
- Keep the offline test suite independent of cloud credentials. Live integration tests require an explicit pytest option.
- Use synthetic data only. Keep credential profiles, workspace URLs, resource IDs, tokens and generated runtime state outside version control.
- Keep the query application read-only. Run ingestion and index mutation with a separate operator identity.
- Verify current platform constraints before changing cloud configuration. Do not push or provision billable infrastructure without approval.
- Record measured evidence and outstanding validation in VALIDATION_REPORT.md and PROJECT_STATUS.md.
