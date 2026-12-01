"""Command-line entry points for the portfolio demo and operator workflows."""

from __future__ import annotations

import argparse
import json
import logging
import os
from dataclasses import asdict
from pathlib import Path
from time import monotonic

from enterprise_rag.telemetry import configure_logging


def main() -> int:
    """Run a command and emit a JSON response or a redacted operator error."""
    configure_logging()
    parser = argparse.ArgumentParser(prog="enterprise-rag")
    commands = parser.add_subparsers(dest="command", required=True)
    synthetic = commands.add_parser("generate", help="Create synthetic input files")
    synthetic.add_argument("--source", type=Path, default=Path("data/generated"))
    ingestion = commands.add_parser("ingest", help="Publish a local source inventory")
    ingestion.add_argument("--source", type=Path, default=Path("data/generated"))
    ingestion.add_argument("--allow-empty", action="store_true")
    ask = commands.add_parser("ask", help="Run the configured QA workflow")
    ask.add_argument("question")
    evaluation = commands.add_parser("evaluate", help="Run the local evaluation and regression")
    evaluation.add_argument("--cases", type=Path, default=Path("evaluation/cases.json"))
    evaluation.add_argument("--report", type=Path, default=Path("reports/local_evaluation.json"))
    evaluation.add_argument(
        "--retrieval-challenge", type=Path, default=Path("evaluation/retrieval_challenge.json")
    )
    stage = commands.add_parser("stage-volume", help="Publish an inventory into a managed volume")
    stage.add_argument("--volume", required=True)
    source = stage.add_mutually_exclusive_group(required=True)
    source.add_argument("--source", type=Path)
    source.add_argument("--s3-bucket")
    stage.add_argument("--s3-prefix")
    stage.add_argument("--allow-empty", action="store_true")
    index = commands.add_parser(
        "create-index", help="Create triggered Delta Sync on an existing endpoint"
    )
    for name in ("endpoint", "index", "catalog", "schema", "embedding"):
        index.add_argument("--" + name, required=True)
    sync = commands.add_parser("sync-index", help="Trigger an existing Delta Sync index")
    sync.add_argument("--index", required=True)
    args = parser.parse_args()
    try:
        output, code = _dispatch(args)
    except Exception as error:
        logging.getLogger(__name__).error(
            "command_failed",
            extra={
                "event": {
                    "operation": args.command,
                    "error_type": type(error).__name__,
                    "code": getattr(error, "code", "operation_error"),
                }
            },
        )
        return 1
    print(json.dumps(output, indent=2, ensure_ascii=True))
    return code


def _dispatch(args: argparse.Namespace) -> tuple[dict, int]:
    if args.command == "generate":
        from enterprise_rag.synthetic import generate

        return {"source": str(generate(args.source))}, 0
    if args.command == "ingest":
        from enterprise_rag.config import Settings
        from enterprise_rag.store import ingest

        settings = Settings.from_env()
        if settings.mode != "local":
            raise ValueError("Use the Databricks ingestion job for cloud publication")
        batch = ingest(args.source, settings, allow_empty=args.allow_empty)
        return {"run_id": batch.run_id, **batch.counts()}, 0
    if args.command == "ask":
        from enterprise_rag.config import Settings
        from enterprise_rag.runtime import build_agent

        answer = build_agent(Settings.from_env()).ask(args.question)
        return asdict(answer), int(answer.status == "unavailable")
    if args.command == "evaluate":
        from enterprise_rag.config import Settings
        from enterprise_rag.evaluation import evaluate

        report = evaluate(args.cases, args.report, Settings.from_env(), args.retrieval_challenge)
        return {"report": str(args.report), "passed": report["passed"]}, int(not report["passed"])
    from enterprise_rag.cloud import Workspace, create_index, sync_index

    workspace = Workspace()
    try:
        if args.command == "stage-volume":
            from enterprise_rag.ingestion import snapshot
            from enterprise_rag.relay import publish_volume, read_s3

            if args.s3_bucket and not args.s3_prefix:
                raise ValueError("Specify a dedicated --s3-prefix")
            if args.source is not None and args.s3_prefix:
                raise ValueError("--s3-prefix requires --s3-bucket")
            objects = (
                snapshot(args.source)
                if args.source is not None
                else read_s3(
                    args.s3_bucket,
                    args.s3_prefix,
                    expected_owner=os.getenv("RAG_S3_EXPECTED_OWNER") or None,
                )
            )
            path = publish_volume(workspace, args.volume, objects, allow_empty=args.allow_empty)
            return {"snapshot_path": path, "objects": len(objects)}, 0
        if args.command == "create-index":
            create_index(
                workspace,
                endpoint=args.endpoint,
                embedding=args.embedding,
                catalog=args.catalog,
                schema=args.schema,
                index=args.index,
                deadline=monotonic() + 30,
            )
            return {"created": True}, 0
        sync_index(workspace, args.index, monotonic() + 30)
        return {"triggered": True}, 0
    finally:
        workspace.close()


if __name__ == "__main__":
    raise SystemExit(main())
