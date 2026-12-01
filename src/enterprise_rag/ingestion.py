"""Validate files and plan append-only revisions across storage backends."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from enterprise_rag.config import Settings
from enterprise_rag.security import suspicious
from enterprise_rag.synthetic import SERVICES

FORMATS = {".pdf", ".md", ".txt", ".json", ".csv"}
MAX_BYTES = 2_000_000
MAX_TEXT = 250_000
MAX_FILES = 500
MAX_SNAPSHOT_BYTES = 50_000_000
PARSER_REVISION = "parser-2"
TABLE_FILES = {
    "tables/incidents.csv": "incidents",
    "tables/metrics.csv": "metrics",
    "tables/assets.json": "assets",
}
TABLE_FIELDS = {
    "incidents": {
        "incident_id": "STRING",
        "service": "STRING",
        "severity": "STRING",
        "downtime_minutes": "BIGINT",
        "day": "STRING",
    },
    "metrics": {
        "metric_id": "STRING",
        "service": "STRING",
        "latency_ms": "BIGINT",
        "requests": "BIGINT",
        "day": "STRING",
    },
    "assets": {
        "asset_id": "STRING",
        "service": "STRING",
        "owner": "STRING",
        "environment": "STRING",
    },
}
ID_FIELDS = {"incidents": "incident_id", "metrics": "metric_id", "assets": "asset_id"}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Object:
    path: str
    content: bytes
    modified_at: str

    @property
    def source_id(self) -> str:
        return digest(self.path.encode())

    @property
    def content_hash(self) -> str:
        return digest(self.content)


@dataclass(frozen=True)
class SourceSnapshot:
    objects: tuple[Object, ...]
    published_at: str | None


@dataclass(frozen=True)
class Revision:
    source_id: str
    path: str
    version: int
    content_hash: str
    modified_at: str
    ingested_at: str
    run_id: str
    status: str
    kind: str
    payload: str
    error: str
    pipeline: str


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    source_id: str
    path: str
    version: int
    ordinal: int
    page: int
    service: str
    text: str


@dataclass(frozen=True)
class Batch:
    run_id: str
    timestamp: str
    scanned: int
    unchanged: int
    changes: tuple[Revision, ...]
    objects: tuple[Object, ...]

    def counts(self) -> dict[str, int]:
        """Summarize dispositions without emitting filenames or content."""
        return {
            "scanned": self.scanned,
            "unchanged": self.unchanged,
            "changed": len(self.changes),
            "added": sum(r.version == 1 and r.status == "active" for r in self.changes),
            "updated": sum(r.version > 1 and r.status == "active" for r in self.changes),
            "deleted": sum(r.status == "deleted" for r in self.changes),
            "quarantined": sum(r.status == "quarantined" for r in self.changes),
        }


def safe_path(value: str) -> str:
    """Require relative, portable names before using object keys as paths."""
    parts = value.split("/")
    if len(value) > 220 or any(
        not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}", part)
        or part.endswith(".")
        or part.split(".")[0].upper()
        in {
            "CON",
            "PRN",
            "AUX",
            "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10)),
        }
        for part in parts
    ):
        raise ValueError("Unsafe source path")
    return value


def snapshot(root: Path, *, manifest_required: bool = False) -> tuple[Object, ...]:
    """Read a complete bounded inventory. Any failed read aborts the snapshot."""
    return read_snapshot(root, manifest_required=manifest_required).objects


def _timestamp(value: object) -> str:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Invalid snapshot timestamp")
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Snapshot timestamp requires a timezone")
    return stamp.astimezone(UTC).isoformat(timespec="microseconds")


def read_snapshot(root: Path, *, manifest_required: bool = False) -> SourceSnapshot:
    """Load source bytes and a relay publication time from the same verified manifest."""
    if not root.is_dir() or root.is_symlink() or root.is_junction():
        raise FileNotFoundError("Source directory is missing or is a link")
    manifest = root / ".ready.json"
    expected, published_at = None, None
    if manifest.exists() or manifest_required:
        if manifest.is_symlink() or manifest.stat().st_size > 200_000:
            raise ValueError("Invalid snapshot manifest")
        expected = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=_unique_json)
        if isinstance(expected, dict) and set(expected) == {"published_at", "objects"}:
            published_at = _timestamp(expected["published_at"])
            expected = expected["objects"]
        if not isinstance(expected, dict) or len(expected) > MAX_FILES:
            raise ValueError("Invalid snapshot manifest")
        for key, entry in expected.items():
            safe_path(key)
            if isinstance(entry, str):
                entry = {"content_hash": entry}
                expected[key] = entry
            if (
                not isinstance(entry, dict)
                or set(entry) - {"content_hash", "modified_at"}
                or not isinstance(entry.get("content_hash"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", entry["content_hash"])
            ):
                raise ValueError("Invalid snapshot manifest")
            if "modified_at" in entry:
                _timestamp(entry["modified_at"])
    inventory = []
    seen: set[str] = set()
    total_bytes = 0
    for folder, directories, names in root.walk(follow_symlinks=False, on_error=_raise):
        if folder.relative_to(root).parts and len(folder.relative_to(root).parts) > 8:
            raise ValueError("Source directory exceeds depth limit")
        for name in (*directories, *names):
            item = folder / name
            if item.is_symlink() or item.is_junction():
                raise ValueError("Source snapshot contains a link")
        for name in sorted(names):
            path = folder / name
            if path == manifest or path.suffix.lower() not in FORMATS:
                continue
            relative = safe_path(path.relative_to(root).as_posix())
            if relative.casefold() in seen or not path.is_file():
                raise ValueError("Source inventory contains duplicate names or nonregular files")
            seen.add(relative.casefold())
            before = path.stat()
            if before.st_size > MAX_BYTES or len(inventory) >= MAX_FILES:
                raise ValueError("Source object size or snapshot file count exceeds limit")
            with path.open("rb") as handle:
                data = handle.read(MAX_BYTES + 1)
            total_bytes += len(data)
            if total_bytes > MAX_SNAPSHOT_BYTES:
                raise ValueError("Snapshot exceeds total byte limit")
            after = path.stat()
            if (
                before.st_size != len(data)
                or after.st_size != len(data)
                or before.st_mtime_ns != after.st_mtime_ns
            ):
                raise ValueError("Source changed while reading inventory")
            modified = datetime.fromtimestamp(after.st_mtime, UTC).isoformat()
            inventory.append(Object(relative, data, modified))
    inventory.sort(key=lambda item: item.path)
    if expected is not None:
        if {path: entry["content_hash"] for path, entry in expected.items()} != {
            obj.path: obj.content_hash for obj in inventory
        }:
            raise ValueError("Source snapshot does not match its publication manifest")
        inventory = [
            replace(obj, modified_at=expected[obj.path].get("modified_at", obj.modified_at))
            for obj in inventory
        ]
    return SourceSnapshot(tuple(inventory), published_at)


def _raise(error: OSError) -> None:
    raise error


def _records(obj: Object, kind: str) -> list[dict]:
    text = obj.content.decode("utf-8-sig")
    if obj.path.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(text), strict=True)
        if reader.fieldnames is None or sorted(reader.fieldnames) != sorted(TABLE_FIELDS[kind]):
            raise ValueError("Record fields do not match schema")
        rows = list(reader)
    else:
        rows = json.loads(text, object_pairs_hook=_unique_json)
    if not isinstance(rows, list) or not rows or len(rows) > 10000:
        raise ValueError("Invalid number of records")
    ids: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or row.keys() != TABLE_FIELDS[kind].keys():
            raise ValueError("Record fields do not match schema")
        for key, field in TABLE_FIELDS[kind].items():
            value = row[key]
            if field == "BIGINT" and re.fullmatch(r"[0-9]{1,9}", str(value)):
                row[key] = int(value)
            elif field != "STRING" or not isinstance(value, str) or not 1 <= len(value) <= 80:
                raise ValueError("Invalid record value")
            elif not re.fullmatch(r"[\w .-]+", value):
                raise ValueError("Invalid record characters")
        key = row[ID_FIELDS[kind]]
        if key in ids or row["service"] not in SERVICES:
            raise ValueError("Duplicate record ID or unknown service")
        ids.add(key)
        if "day" in row and date.fromisoformat(row["day"]).isoformat() != row["day"]:
            raise ValueError("Expected canonical ISO day")
        if "severity" in row and row["severity"] not in {"sev1", "sev2", "sev3", "sev4"}:
            raise ValueError("Invalid severity")
        if "environment" in row and row["environment"] not in {"production", "staging"}:
            raise ValueError("Invalid environment")
    return rows


def _unique_json(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return result


def _document(obj: Object) -> list[str]:
    suffix = Path(obj.path).suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(io.BytesIO(obj.content))
        if reader.is_encrypted or len(reader.pages) > 50:
            raise ValueError("Encrypted or oversized PDF")
        pages = [page.extract_text() for page in reader.pages]
    else:
        text = obj.content.decode("utf-8-sig")
        if suffix == ".json":
            text = json.dumps(json.loads(text, object_pairs_hook=_unique_json), ensure_ascii=False)
        if suffix == ".csv":
            rows = list(csv.reader(io.StringIO(text), strict=True))
            if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
                raise ValueError("Invalid CSV shape")
            text = "\n".join(" | ".join(row) for row in rows)
        pages = [text]
    clean = [" ".join(page.split()) for page in pages]
    if not any(clean) or sum(map(len, clean)) > MAX_TEXT or any("\x00" in page for page in clean):
        raise ValueError("Empty or oversized extracted text")
    return clean


def plan(
    objects: tuple[Object, ...],
    latest: dict[str, Revision],
    settings: Settings,
    run_id: str,
    *,
    allow_empty: bool = False,
) -> Batch:
    """Create revisions for content changes, restored sources and tombstones."""
    if not objects and not allow_empty:
        raise ValueError("Empty source snapshot requires explicit permission")
    timestamp = now()
    pipeline = f"{PARSER_REVISION}:{settings.chunk_words}:{settings.chunk_overlap}"
    revisions, changed_objects = [], []
    seen = set()
    unchanged = 0
    for obj in objects:
        key, fingerprint = obj.source_id, obj.content_hash
        previous = latest.get(key)
        seen.add(key)
        if (
            previous
            and previous.status != "deleted"
            and previous.content_hash == fingerprint
            and previous.pipeline == pipeline
        ):
            unchanged += 1
            continue
        kind = TABLE_FILES.get(obj.path, "document")
        status, error = "active", ""
        try:
            parsed = _document(obj) if kind == "document" else _records(obj, kind)
            if kind == "document" and suspicious(" ".join(parsed)):
                status, error, payload = "quarantined", "instruction_like_source", "[]"
            else:
                payload = json.dumps(parsed)
        except (
            ValueError,
            PyPdfError,
            csv.Error,
            RecursionError,
            KeyError,
            TypeError,
            OverflowError,
        ):
            status, error, payload = "quarantined", "invalid_source", "[]"
        version = previous.version + 1 if previous else 1
        revisions.append(
            Revision(
                key,
                obj.path,
                version,
                fingerprint,
                obj.modified_at,
                timestamp,
                run_id,
                status,
                kind,
                payload,
                error,
                pipeline,
            )
        )
        changed_objects.append(obj)
    for missing in sorted(latest.keys() - seen):
        old = latest[missing]
        if old.status != "deleted":
            revisions.append(
                Revision(
                    missing,
                    old.path,
                    old.version + 1,
                    old.content_hash,
                    old.modified_at,
                    timestamp,
                    run_id,
                    "deleted",
                    old.kind,
                    "[]",
                    "",
                    pipeline,
                )
            )
    return Batch(
        run_id, timestamp, len(objects), unchanged, tuple(revisions), tuple(changed_objects)
    )


def chunks(revision: Revision) -> list[Chunk]:
    """Derive position-stable chunk IDs from a published document revision."""
    if revision.status != "active" or revision.kind != "document":
        return []
    _, raw_size, raw_overlap = revision.pipeline.split(":")
    size, overlap = int(raw_size), int(raw_overlap)
    result = []
    tags = re.findall(r"[a-z]+", revision.path.lower())
    service = next((tag for tag in tags if tag in SERVICES), "shared")
    ordinal = 0
    for page, text in enumerate(json.loads(revision.payload), start=1):
        words = text.split()
        for start in range(0, len(words), size - overlap):
            key = digest(f"{revision.source_id}:{revision.version}:{ordinal}".encode())
            result.append(
                Chunk(
                    key,
                    revision.source_id,
                    revision.path,
                    revision.version,
                    ordinal,
                    page,
                    service,
                    " ".join(words[start : start + size]),
                )
            )
            ordinal += 1
            if start + size >= len(words):
                break
    return result
