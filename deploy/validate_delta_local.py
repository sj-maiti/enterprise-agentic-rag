"""Verify the Gold chunk change contract against local Delta storage."""

import argparse
import json
import os
from dataclasses import asdict, astuple
from pathlib import Path

from validation_snapshots import prepare

from enterprise_rag.config import Settings
from enterprise_rag.ingestion import Chunk, chunks, plan, snapshot
from enterprise_rag.lakehouse import CHUNK_SCHEMA, _merge

EXPECTED = {
    ("docs/atlas-replay.md", "insert"),
    ("docs/atlas-replay.md", "delete"),
    ("docs/atlas-redis.md", "insert"),
    ("docs/network-triage.pdf", "delete"),
}


def _fixture(root: Path) -> tuple[list[Chunk], list[Chunk], dict]:
    source = root / "source"
    prepare(source)
    settings = Settings()
    initial = plan(snapshot(source / "initial"), {}, settings, "initial")
    latest = {revision.source_id: revision for revision in initial.changes}
    update = plan(snapshot(source / "changed"), latest, settings, "changed")
    latest.update({revision.source_id: revision for revision in update.changes})
    repeat = plan(snapshot(source / "changed"), latest, settings, "repeat")
    return (
        [chunk for revision in initial.changes for chunk in chunks(revision)],
        [chunk for revision in latest.values() for chunk in chunks(revision)],
        {"initial": initial.counts(), "changed": update.counts(), "repeat": repeat.counts()},
    )


def _delta_rs(path: Path, before: list[Chunk], after: list[Chunk]) -> dict:
    import deltalake
    import pyarrow as pa
    from deltalake import DeltaTable, write_deltalake

    data = pa.Table.from_pylist([asdict(row) for row in after])
    write_deltalake(
        path,
        pa.Table.from_pylist([asdict(row) for row in before]),
        configuration={"delta.enableChangeDataFeed": "true"},
    )
    previous = DeltaTable(path)
    original_version = previous.version()

    def merge(table: DeltaTable) -> dict:
        return (
            table.merge(data, "src.chunk_id=dest.chunk_id", source_alias="src", target_alias="dest")
            .when_not_matched_insert_all()
            .when_not_matched_by_source_delete()
            .execute()
        )

    merge(previous)
    current = DeltaTable(path)
    changed_version = current.version()
    cdf = pa.table(
        current.load_cdf(
            starting_version=original_version + 1,
            ending_version=changed_version,
            columns=["path", "_change_type"],
        )
    ).to_pylist()
    active = current.to_pyarrow_table(columns=["chunk_id"]).column("chunk_id").to_pylist()
    repeat = merge(current)
    if repeat["num_target_rows_inserted"] or repeat["num_target_rows_deleted"]:
        raise RuntimeError("The unchanged Delta input produced additional row changes")
    return {
        "engine": "delta-rs",
        "delta_version": deltalake.__version__,
        "table_versions": [original_version, changed_version, DeltaTable(path).version()],
        "active": active,
        "changes": [(row["path"], row["_change_type"]) for row in cdf],
    }


def _spark(
    path: Path,
    before: list[Chunk],
    after: list[Chunk],
    delta_jars: list[Path],
) -> dict:
    from delta import configure_spark_with_delta_pip
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.master("local[1]")
        .appName("northstar-gold-validation")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.driver.host", "127.0.0.1")
        .config("spark.sql.warehouse.dir", (path.parent / "spark-warehouse").as_uri())
        .config("spark.jars.ivy", str(path.parent / "ivy"))
        .config("spark.jars.repositories", "https://repo.maven.apache.org/maven2")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config(
            "spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog"
        )
    )
    if delta_jars:
        classpath = os.pathsep.join(str(jar.resolve(strict=True)) for jar in delta_jars)
        builder.config("spark.driver.extraClassPath", classpath)
    else:
        builder = configure_spark_with_delta_pip(builder)
    spark = builder.getOrCreate()
    location = path.as_uri()
    try:
        if spark.sql("SELECT SUM(id) FROM RANGE(5)").first()[0] != 10:
            raise RuntimeError("The local Spark SQL smoke query returned an unexpected result")
        print(f"Spark {spark.version} local SQL smoke passed", flush=True)
        spark.createDataFrame([astuple(row) for row in before], CHUNK_SCHEMA).write.format(
            "delta"
        ).option("delta.enableChangeDataFeed", "true").save(location)
        name = f"delta.`{location}`"
        _merge(
            spark,
            name,
            CHUNK_SCHEMA,
            [astuple(row) for row in after],
            ("chunk_id",),
            remove_absent=True,
        )
        version = spark.sql(f"DESCRIBE HISTORY {name} LIMIT 1").first().version
        _merge(
            spark,
            name,
            CHUNK_SCHEMA,
            [astuple(row) for row in after],
            ("chunk_id",),
            remove_absent=True,
        )
        final = spark.sql(f"DESCRIBE HISTORY {name} LIMIT 1").first().version
        changes = (
            spark.read.format("delta")
            .option("readChangeFeed", "true")
            .option("startingVersion", "1")
            .option("endingVersion", str(final))
            .load(location)
            .select("path", "_change_type")
            .collect()
        )
        active = spark.read.format("delta").load(location).select("chunk_id").collect()
        return {
            "engine": "spark",
            "spark_version": spark.version,
            "active": [row[0] for row in active],
            "table_versions": [0, version, final],
            "changes": [tuple(row) for row in changes],
        }
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=("spark", "delta-rs"), required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--delta-jars", nargs="+", default=[], type=Path)
    args = parser.parse_args()
    root = args.work.resolve()
    root.mkdir(parents=True, exist_ok=False)
    initial, changed, counts = _fixture(root)
    table = root / "gold"
    result = (
        _spark(table, initial, changed, args.delta_jars)
        if args.engine == "spark"
        else _delta_rs(table, initial, changed)
    )
    changes = result.pop("changes")
    if set(changes) != EXPECTED or len(changes) != len(EXPECTED):
        raise RuntimeError("Delta change feed did not match the expected inserts and deletes")
    active = result.pop("active")
    if sorted(active) != sorted(row.chunk_id for row in changed):
        raise RuntimeError("The active Delta chunks did not match the changed inventory")
    result.update(changes=sorted(changes), active_chunks=len(active), publications=counts)
    args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Local {args.engine} Delta CDF verified")


if __name__ == "__main__":
    main()
