"""Databricks serverless job for versioned Unity Catalog Delta publication."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import astuple
from pathlib import Path, PurePosixPath
from uuid import uuid4

from enterprise_rag.config import Settings, identifier
from enterprise_rag.ingestion import (
    PARSER_REVISION,
    TABLE_FIELDS,
    Batch,
    Revision,
    chunks,
    digest,
    plan,
    read_snapshot,
)
from enterprise_rag.telemetry import configure_logging

REVISION_SCHEMA = (
    "source_id STRING, path STRING, version BIGINT, content_hash STRING, modified_at STRING, "
    "ingested_at STRING, run_id STRING, status STRING, kind STRING, payload STRING, "
    "error STRING, pipeline STRING"
)
CHUNK_SCHEMA = (
    "chunk_id STRING, source_id STRING, path STRING, version BIGINT, ordinal BIGINT, "
    "page BIGINT, service STRING, text STRING"
)
RUN_SCHEMA = (
    "run_id STRING, ingested_at STRING, source_key STRING, inventory_hash STRING, "
    "status STRING, summary STRING"
)
OBJECT_SCHEMA = "content_hash STRING, content BINARY, first_seen_at STRING"


def volume_path(value: str) -> str:
    """Validate a Unity Catalog volume path before reading or writing it."""
    path = PurePosixPath(value)
    if (
        not value.startswith("/Volumes/")
        or str(path) != value
        or len(path.parts) < 5
        or any(
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", part) or part in {".", ".."}
            for part in path.parts[2:]
        )
    ):
        raise ValueError("Expected an absolute Unity Catalog volume path")
    return value


def _merge(
    spark,
    table: str,
    schema: str,
    rows: list[tuple],
    keys: tuple[str, ...],
    *,
    replace: bool = False,
    remove_absent: bool = False,
) -> None:
    if not rows and not remove_absent:
        return
    view = "_stage_" + uuid4().hex
    spark.createDataFrame(rows, schema).createOrReplaceTempView(view)
    match = " AND ".join(f"dest.{column}=src.{column}" for column in keys)
    update = "WHEN MATCHED THEN UPDATE SET *" if replace else ""
    delete = "WHEN NOT MATCHED BY SOURCE THEN DELETE" if remove_absent else ""
    try:
        spark.sql(f"""
            MERGE INTO {table} AS dest USING {view} AS src ON {match}
            {update}
            WHEN NOT MATCHED THEN INSERT *
            {delete}
        """).collect()
    finally:
        spark.catalog.dropTempView(view)


def _initialize(spark, namespace: str) -> None:
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {namespace}").collect()
    for table, schema in (
        ("bronze_objects", OBJECT_SCHEMA),
        ("bronze_runs", RUN_SCHEMA),
        ("bronze_source", "id BIGINT, source_key STRING"),
        ("silver_revisions", REVISION_SCHEMA),
        ("gold_chunks", CHUNK_SCHEMA),
    ):
        cdf = "TBLPROPERTIES (delta.enableChangeDataFeed = true)" if table == "gold_chunks" else ""
        spark.sql(
            f"CREATE TABLE IF NOT EXISTS {namespace}.{table} ({schema}) USING DELTA {cdf}"
        ).collect()
    spark.sql(f"""
        CREATE VIEW IF NOT EXISTS {namespace}.silver_current AS
        SELECT * FROM {namespace}.silver_revisions
        QUALIFY ROW_NUMBER() OVER (PARTITION BY source_id ORDER BY version DESC) = 1
    """).collect()
    spark.sql(f"""
        CREATE VIEW IF NOT EXISTS {namespace}.silver_quarantine AS
        SELECT source_id, path, version, content_hash, ingested_at, run_id, error
        FROM {namespace}.silver_revisions WHERE status = 'quarantined'
    """).collect()
    spark.sql(f"""
        CREATE VIEW IF NOT EXISTS {namespace}.gold_verified_chunks AS
        SELECT g.* FROM {namespace}.gold_chunks g JOIN {namespace}.silver_current s
        ON g.source_id=s.source_id AND g.version=s.version
        WHERE s.status='active'
    """).collect()
    for name, fields in TABLE_FIELDS.items():
        record = ", ".join(f"{key}:{kind}" for key, kind in fields.items())
        aliases = ", ".join(f"x.{key} AS {key}" for key in fields)
        spark.sql(f"""
            CREATE VIEW IF NOT EXISTS {namespace}.gold_{name} AS
            SELECT {aliases}, s.path AS source_path, s.version AS source_version
            FROM {namespace}.silver_current s
            LATERAL VIEW EXPLODE(FROM_JSON(s.payload, 'ARRAY<STRUCT<{record}>>')) j AS x
            WHERE s.status='active' AND s.kind='{name}'
        """).collect()


def verify_publication_order(
    published_at: str | None,
    fingerprint: str,
    previous_time: str | None,
    previous_fingerprint: str | None,
) -> None:
    """Allow an exact repeat and reject an older relay snapshot."""
    if previous_time is None:
        return
    if published_at is None or published_at < previous_time:
        raise ValueError("Source publication is older than the current inventory")
    if published_at == previous_time and fingerprint != previous_fingerprint:
        raise ValueError("Source publication timestamp was reused for different contents")


def publish(
    spark,
    *,
    catalog: str,
    schema: str,
    source: str,
    source_key: str,
    settings: Settings,
    run_id: str,
    manifest_required: bool = True,
    allow_empty: bool = False,
) -> dict[str, int]:
    """Publish from one authoritative feed using a single-concurrency Databricks job."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", source_key) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,64}", run_id
    ):
        raise ValueError("Invalid source or execution key")
    namespace = f"{identifier(catalog)}.{identifier(schema)}"
    inventory = read_snapshot(Path(volume_path(source)), manifest_required=manifest_required)
    objects = inventory.objects
    if manifest_required and inventory.published_at is None:
        raise ValueError("Restage the relay snapshot with a publication timestamp")
    if not objects and not allow_empty:
        raise ValueError("Empty source snapshot requires explicit permission")
    source_hash = digest(
        json.dumps([(item.path, item.content_hash, item.modified_at) for item in objects]).encode()
    )
    fingerprint = digest(
        json.dumps(
            {
                "source_hash": source_hash,
                "published_at": inventory.published_at,
                "chunk_words": settings.chunk_words,
                "chunk_overlap": settings.chunk_overlap,
                "parser": PARSER_REVISION,
            },
            sort_keys=True,
        ).encode()
    )
    _initialize(spark, namespace)
    _merge(
        spark,
        f"{namespace}.bronze_source",
        "id LONG, source_key STRING",
        [(1, source_key)],
        ("id",),
    )
    binding = spark.table(f"{namespace}.bronze_source").where("id = 1").collect()
    if len(binding) != 1 or binding[0].source_key != source_key:
        raise ValueError("Lakehouse is bound to a different source")
    audit = spark.table(f"{namespace}.bronze_runs").where(f"run_id='{run_id}'").collect()
    if audit and audit[0].inventory_hash != fingerprint:
        raise ValueError("Execution key was already bound to another inventory")
    if audit and audit[0].status == "published":
        original = json.loads(audit[0].summary)
        return original.get("counts", original)
    newest = spark.sql(
        f"""
        SELECT GET_JSON_OBJECT(summary, '$.source_hash') AS source_hash,
               GET_JSON_OBJECT(summary, '$.published_at') AS publication_time
        FROM {namespace}.bronze_runs
        WHERE run_id <> :run_id AND GET_JSON_OBJECT(summary, '$.published_at') IS NOT NULL
        ORDER BY publication_time DESC LIMIT 1
    """,
        args={"run_id": run_id},
    ).collect()
    if newest:
        verify_publication_order(
            inventory.published_at, source_hash, newest[0].publication_time, newest[0].source_hash
        )
    latest = {
        row.source_id: Revision(**row.asDict())
        for row in spark.sql(
            f"""
            SELECT * FROM {namespace}.silver_revisions
            WHERE run_id <> :run_id
            QUALIFY ROW_NUMBER() OVER (PARTITION BY source_id ORDER BY version DESC) = 1
        """,
            args={"run_id": run_id},
        ).collect()
    }
    batch = plan(objects, latest, settings, run_id, allow_empty=allow_empty)
    if audit and any(row.ingested_at > audit[0].ingested_at for row in latest.values()):
        raise ValueError("A newer run published revisions; use its snapshot when recovering")
    started = audit[0].ingested_at if audit else batch.timestamp
    summary = json.dumps(
        {
            "counts": batch.counts(),
            "published_at": inventory.published_at,
            "source_hash": source_hash,
        },
        sort_keys=True,
    )
    _merge(
        spark,
        f"{namespace}.bronze_runs",
        RUN_SCHEMA,
        [(run_id, started, source_key, fingerprint, "publishing", summary)],
        ("run_id",),
    )
    _archive(spark, namespace, batch)
    _merge(
        spark,
        f"{namespace}.silver_revisions",
        REVISION_SCHEMA,
        [astuple(revision) for revision in batch.changes],
        ("source_id", "version"),
    )
    active = (
        spark.table(f"{namespace}.silver_current")
        .where("status='active' AND kind='document'")
        .collect()
    )
    projected = [astuple(chunk) for row in active for chunk in chunks(Revision(**row.asDict()))]
    _merge(
        spark,
        f"{namespace}.gold_chunks",
        CHUNK_SCHEMA,
        projected,
        ("chunk_id",),
        remove_absent=True,
    )
    _merge(
        spark,
        f"{namespace}.bronze_runs",
        RUN_SCHEMA,
        [(run_id, started, source_key, fingerprint, "published", summary)],
        ("run_id",),
        replace=True,
    )
    return batch.counts()


def _archive(spark, namespace: str, batch: Batch) -> None:
    unique = {item.content_hash: item.content for item in batch.objects}
    staged, size = [], 0
    for key, content in unique.items():
        if size + len(content) > 3_000_000:
            _merge(spark, f"{namespace}.bronze_objects", OBJECT_SCHEMA, staged, ("content_hash",))
            staged, size = [], 0
        staged.append((key, content, batch.timestamp))
        size += len(content)
    _merge(spark, f"{namespace}.bronze_objects", OBJECT_SCHEMA, staged, ("content_hash",))


def main() -> None:
    """Run inside a Databricks serverless Python script task."""
    from pyspark.sql import SparkSession

    configure_logging()
    parser = argparse.ArgumentParser()
    for name in ("catalog", "schema", "source", "source-key", "run-id"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--native-volume", action="store_true")
    parser.add_argument("--allow-empty", action="store_true")
    parser.add_argument("--chunk-words", type=int, default=100)
    parser.add_argument("--chunk-overlap", type=int, default=20)
    args = parser.parse_args()
    result = publish(
        SparkSession.builder.getOrCreate(),
        catalog=args.catalog,
        schema=args.schema,
        source=args.source,
        source_key=args.source_key,
        run_id=args.run_id,
        manifest_required=not args.native_volume,
        allow_empty=args.allow_empty,
        settings=Settings(chunk_words=args.chunk_words, chunk_overlap=args.chunk_overlap),
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
