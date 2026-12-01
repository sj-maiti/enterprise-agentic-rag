"""Transactional local persistence for source history and Gold projections."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import astuple, fields
from pathlib import Path
from uuid import uuid4

from enterprise_rag.config import Settings
from enterprise_rag.ingestion import (
    ID_FIELDS,
    TABLE_FIELDS,
    Batch,
    Chunk,
    Revision,
    chunks,
    plan,
    snapshot,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS bronze_objects (
    content_hash TEXT PRIMARY KEY, content BLOB NOT NULL, first_seen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bronze_runs (
    run_id TEXT PRIMARY KEY, ingested_at TEXT NOT NULL, source_root TEXT NOT NULL,
    status TEXT NOT NULL, summary TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS silver_revisions (
    source_id TEXT NOT NULL, path TEXT NOT NULL, version INTEGER NOT NULL,
    content_hash TEXT NOT NULL REFERENCES bronze_objects (content_hash),
    modified_at TEXT NOT NULL, ingested_at TEXT NOT NULL, run_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active','quarantined','deleted')),
    kind TEXT NOT NULL, payload TEXT NOT NULL, error TEXT NOT NULL, pipeline TEXT NOT NULL,
    PRIMARY KEY (source_id, version)
);
CREATE VIEW IF NOT EXISTS silver_quarantine AS
    SELECT source_id, path, version, content_hash, ingested_at, run_id, error
    FROM silver_revisions WHERE status = 'quarantined';
CREATE TABLE IF NOT EXISTS gold_chunks (
    chunk_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, path TEXT NOT NULL,
    version INTEGER NOT NULL, ordinal INTEGER NOT NULL, page INTEGER NOT NULL,
    service TEXT NOT NULL, text TEXT NOT NULL,
    FOREIGN KEY (source_id, version) REFERENCES silver_revisions (source_id, version)
);
CREATE INDEX IF NOT EXISTS gold_source ON gold_chunks (source_id);
"""


def reader(path: Path) -> sqlite3.Connection:
    """Open a database handle that cannot write or create files."""
    handle = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.25)
    handle.execute("PRAGMA query_only=ON")
    handle.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
    return handle


def ingest(root: Path, settings: Settings, *, allow_empty: bool = False) -> Batch:
    """Publish an inventory, revisions, Gold changes and an audit row atomically."""
    path = settings.state
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            for table, columns in TABLE_FIELDS.items():
                definitions = [
                    f"{key} {'INTEGER' if kind == 'BIGINT' else 'TEXT'} "
                    + ("PRIMARY KEY" if key == ID_FIELDS[table] else "NOT NULL")
                    for key, kind in columns.items()
                ]
                definitions += ["source_path TEXT NOT NULL", "source_version INTEGER NOT NULL"]
                conn.execute(f"CREATE TABLE IF NOT EXISTS gold_{table} ({', '.join(definitions)})")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS source_binding (id INTEGER PRIMARY KEY, root TEXT)"
            )
            binding = conn.execute("SELECT root FROM source_binding WHERE id = 1").fetchone()
            resolved = str(root.resolve())
            if binding and binding[0] != resolved:
                raise ValueError("This lakehouse is bound to a different source root")
            conn.execute("INSERT OR IGNORE INTO source_binding VALUES (1, ?)", (resolved,))
            objects = snapshot(root)
            latest = {
                row[0]: Revision(*row)
                for row in conn.execute("""
                    SELECT r.* FROM silver_revisions r JOIN (
                        SELECT source_id, max(version) AS version
                        FROM silver_revisions GROUP BY source_id
                    ) m ON r.source_id=m.source_id AND r.version=m.version
                """)
            }
            batch = plan(objects, latest, settings, uuid4().hex, allow_empty=allow_empty)
            conn.executemany(
                "INSERT OR IGNORE INTO bronze_objects VALUES (?, ?, ?)",
                ((obj.content_hash, obj.content, batch.timestamp) for obj in batch.objects),
            )
            marks = ", ".join("?" for _ in fields(Revision))
            conn.executemany(
                f"INSERT INTO silver_revisions VALUES ({marks})",
                (astuple(revision) for revision in batch.changes),
            )
            for revision in batch.changes:
                if revision.kind == "document":
                    conn.execute(
                        "DELETE FROM gold_chunks WHERE source_id = ?", (revision.source_id,)
                    )
                    conn.executemany(
                        "INSERT INTO gold_chunks VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (astuple(chunk) for chunk in chunks(revision)),
                    )
                else:
                    _project_records(conn, revision)
            conn.execute(
                "INSERT INTO bronze_runs VALUES (?, ?, ?, ?, ?)",
                (
                    batch.run_id,
                    batch.timestamp,
                    "local",
                    "published",
                    json.dumps(batch.counts(), sort_keys=True),
                ),
            )
    return batch


def _project_records(conn: sqlite3.Connection, revision: Revision) -> None:
    kind = revision.kind
    fields = TABLE_FIELDS[kind]
    conn.execute(f"DELETE FROM gold_{kind}")
    values = ", ".join("?" for _ in range(len(fields) + 2))
    conn.executemany(
        f"INSERT INTO gold_{kind} VALUES ({values})",
        (
            (*[row[key] for key in fields], revision.path, revision.version)
            for row in json.loads(revision.payload)
        ),
    )


def active_chunks(path: Path, known_epoch: int) -> tuple[int, tuple[Chunk, ...]]:
    """Read a consistent chunk snapshot only when the revision ledger advanced."""
    with closing(reader(path)) as conn:
        conn.execute("BEGIN")
        epoch = conn.execute("SELECT coalesce(max(rowid), 0) FROM silver_revisions").fetchone()[0]
        if epoch == known_epoch:
            return epoch, ()
        return epoch, tuple(
            Chunk(*row) for row in conn.execute("SELECT * FROM gold_chunks ORDER BY chunk_id")
        )
