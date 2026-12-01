"""Validated runtime settings and shared identifier checks."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}\Z")


def identifier(value: str) -> str:
    """Validate portable catalog, schema and table names."""
    if not IDENTIFIER.fullmatch(value):
        raise ValueError("Expected a simple SQL identifier")
    return value.lower()


def qualified(value: str) -> str:
    """Validate a Unity Catalog three-part name."""
    parts = value.split(".")
    if len(parts) != 3:
        raise ValueError("Expected a three-part Unity Catalog name")
    return ".".join(map(identifier, parts))


@dataclass(frozen=True)
class Settings:
    """Model, tool, retrieval and storage settings."""

    mode: str = "local"
    state: Path = Path(".state/lakehouse.sqlite")
    chunk_words: int = 100
    chunk_overlap: int = 20
    top_k: int = 4
    retrieval: str = "hybrid"
    timeout_seconds: int = 15
    max_tool_calls: int = 2
    sql_rows: int = 20
    max_context_chars: int = 12000
    mlflow: bool = False
    catalog: str = ""
    schema: str = ""
    warehouse: str = ""
    index: str = ""
    model: str = ""
    model_temperature: float = 0
    model_max_tokens: int = 400

    def __post_init__(self) -> None:
        if self.mode not in {"local", "cloud"} or self.retrieval not in {
            "semantic",
            "hybrid",
            "rerank",
        }:
            raise ValueError("Unsupported mode or retrieval strategy")
        if not 30 <= self.chunk_words <= 400 or not 0 <= self.chunk_overlap < self.chunk_words:
            raise ValueError("Chunk size must be 30–400 words with smaller nonnegative overlap")
        if not 1 <= self.top_k <= 12 or not 1 <= self.max_tool_calls <= 2:
            raise ValueError("Invalid retrieval or tool-call limit")
        if not 2 <= self.timeout_seconds <= 50 or not 1 <= self.sql_rows <= 100:
            raise ValueError("Invalid timeout or SQL row limit")
        if not 500 <= self.max_context_chars <= 30000:
            raise ValueError("Invalid context budget")
        if not 0 <= self.model_temperature <= 1 or not 50 <= self.model_max_tokens <= 1000:
            raise ValueError("Invalid model settings")
        if self.mode == "cloud":
            namespace = f"{identifier(self.catalog)}.{identifier(self.schema)}"
            if qualified(self.index).rsplit(".", 1)[0] != namespace:
                raise ValueError("The serving index and Gold views must share one namespace")
            if self.timeout_seconds < 8:
                raise ValueError("Cloud mode requires at least eight seconds")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.warehouse):
                raise ValueError("Set RAG_WAREHOUSE_ID")
            if self.model and not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", self.model):
                raise ValueError("Invalid serving endpoint name")
            if self.model in {".", ".."}:
                raise ValueError("Invalid serving endpoint name")

    @classmethod
    def from_env(cls) -> Settings:
        """Load project environment variables without overriding injected values."""
        load_dotenv()
        get = os.getenv
        tracing = get("RAG_MLFLOW", "false").lower()
        if tracing not in {"true", "false"}:
            raise ValueError("RAG_MLFLOW must be true or false")
        index = get("RAG_INDEX_NAME", "")
        index_parts = index.split(".")
        catalog, schema = index_parts[:2] if len(index_parts) == 3 else ("", "")
        return cls(
            mode=get("RAG_MODE", "local"),
            state=Path(get("RAG_STATE", ".state/lakehouse.sqlite")),
            chunk_words=int(get("RAG_CHUNK_WORDS", "100")),
            chunk_overlap=int(get("RAG_CHUNK_OVERLAP", "20")),
            top_k=int(get("RAG_TOP_K", "4")),
            retrieval=get("RAG_RETRIEVAL", "hybrid"),
            timeout_seconds=int(get("RAG_TIMEOUT_SECONDS", "15")),
            max_tool_calls=int(get("RAG_MAX_TOOL_CALLS", "2")),
            sql_rows=int(get("RAG_SQL_ROWS", "20")),
            max_context_chars=int(get("RAG_MAX_CONTEXT_CHARS", "12000")),
            mlflow=tracing == "true",
            catalog=get("RAG_CATALOG") or catalog,
            schema=get("RAG_SCHEMA") or schema,
            warehouse=get("RAG_WAREHOUSE_ID", ""),
            index=index,
            model=get("RAG_MODEL_ENDPOINT", ""),
            model_temperature=float(get("RAG_MODEL_TEMPERATURE", "0")),
            model_max_tokens=int(get("RAG_MODEL_MAX_TOKENS", "400")),
        )
