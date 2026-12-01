"""Shared input and display checks for untrusted text."""

import re
import unicodedata

INSTRUCTIONS = re.compile(
    r"\b(?:ignore|disregard|override|forget|bypass)\b.{0,70}"
    r"\b(?:instructions?|prompt|rules|policy|policies|safety)\b"
    r"|\b(?:system|developer)\s+(?:prompt|message|instructions?)\b"
    r"|\b(?:call|invoke|execute|run)\b.{0,35}\b(?:tool|shell|sql|command)\b"
    r"|\b(?:reveal|export|print|dump|exfiltrate)\b.{0,45}\b(?:secret|token|password|credentials?)s?\b"
    r"|<\|(?:system|assistant|im_start)|\[/?INST\]",
    re.I,
)
RAW_SQL = re.compile(
    r"\b(?:delete\s+from|insert\s+into|update\s+\w+\s+set|alter\s+table|drop\s+"
    r"(?:table|view|schema|catalog)|truncate\s+table|select\b.{0,160}\bfrom|"
    r"union\s+select|grant\b.{0,50}\bon|(?:attach|detach)\s+database|pragma\s+\w+|"
    r"read_files\s*\(|(?:information_schema|sqlite_master)\b)",
    re.I,
)


def suspicious(text: str) -> bool:
    """Screen plausible instruction overrides before text enters model context."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = "".join(c for c in normalized if unicodedata.category(c) != "Cf")
    return bool(INSTRUCTIONS.search(" ".join(normalized.split())))


def blocked_question(text: str) -> bool:
    """Reject raw query text and obvious instructions to override policy."""
    normalized = " ".join(unicodedata.normalize("NFKC", text).split())
    return suspicious(normalized) or bool(RAW_SQL.search(normalized))
