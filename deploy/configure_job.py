"""Write a Databricks Jobs API definition using operator-provided paths."""

import argparse
import json
import re
from pathlib import Path

from enterprise_rag.config import identifier
from enterprise_rag.lakehouse import volume_path


def job_definition(
    catalog: str,
    schema: str,
    source: str,
    wheel: str,
    script: str,
    source_key: str,
    *,
    native_volume: bool = False,
    environment_version: str = "4",
) -> dict:
    """Describe a project-scoped, single-writer serverless job."""
    catalog, schema = identifier(catalog), identifier(schema)
    source, wheel = volume_path(source), volume_path(wheel)
    if (
        not re.fullmatch(r"/Workspace/(?:[A-Za-z0-9_@.+-]+/)*[A-Za-z0-9_.-]+\.py", script)
        or any(part in {".", ".."} for part in script.split("/"))
        or not wheel.endswith(".whl")
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", source_key)
        or not re.fullmatch(r"[4-9]", environment_version)
    ):
        raise ValueError("Invalid job script, wheel, source key or serverless environment")
    arguments = [
        "--catalog",
        catalog,
        "--schema",
        schema,
        "--source",
        "{{job.parameters.source}}",
        "--source-key",
        source_key,
        "--run-id",
        "{{job.run_id}}",
    ]
    if native_volume:
        arguments.append("--native-volume")
    return {
        "name": f"{schema}-publish",
        "max_concurrent_runs": 1,
        "timeout_seconds": 900,
        "parameters": [{"name": "source", "default": source}],
        "tasks": [
            {
                "task_key": "publish",
                "environment_key": "cpu",
                "spark_python_task": {
                    "python_file": script,
                    "source": "WORKSPACE",
                    "parameters": arguments,
                },
            }
        ],
        "environments": [
            {
                "environment_key": "cpu",
                "spec": {"environment_version": environment_version, "dependencies": [wheel]},
            }
        ],
    }


def main() -> None:
    """Resolve local arguments and write a Jobs API payload."""
    parser = argparse.ArgumentParser()
    for setting in ("catalog", "schema", "source", "wheel", "script", "source-key"):
        parser.add_argument("--" + setting, required=True)
    parser.add_argument("--native-volume", action="store_true")
    parser.add_argument("--environment-version", default="4")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = job_definition(
        args.catalog,
        args.schema,
        args.source,
        args.wheel,
        args.script,
        args.source_key,
        native_volume=args.native_volume,
        environment_version=args.environment_version,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
