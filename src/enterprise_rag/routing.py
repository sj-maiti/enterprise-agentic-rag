"""Deterministic routing and argument extraction for the operational domain."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

from enterprise_rag.analytics import MetricRequest
from enterprise_rag.synthetic import SERVICES

METRIC_PATTERNS = {
    "avg_latency": r"\b(?:average|mean)\b.*\blatency\b|\blatency\b.*\b(?:average|mean)\b",
    "downtime": r"\b(?:total|sum|how much)\b.*\bdowntime\b|\bdowntime\b.*\btotal\b",
    "incident_count": r"\b(?:how many|count|number of)\b.*\bincidents?\b|\bincident count\b",
    "request_count": r"\b(?:how many|count|total|number of)\b.*\brequests?\b",
    "asset_count": r"\b(?:how many|count|number of)\b.*\bassets?\b|\basset count\b",
}
COMBINE = re.compile(r"\s+(?:and|then)\s+(?:also\s+)?(?=what|which|how|give|cite|summarize)")
DATE_WORD = re.compile(
    r"\b(?:today|yesterday|last|this|past|since|before|after|between|week|quarter|"
    r"20[0-9]{2}(?:-[0-9-]+)?)\b"
)
MONTH = re.compile(
    rf"\b({'|'.join(m.lower() for m in calendar.month_name if m)})\s+(20[0-9]{{2}})\b"
)
UNSUPPORTED = re.compile(
    r"\b(?:excluding|except|without|only|where|grouped|breakdown|by service|per day|per service|"
    r"by severity|greater than|less than|at least|distinct|compare|median|p\d\d|"
    r"most|worst|slowest|top|by environment|never|caused by)\b|[<>=]"
)
UNSUPPORTED_RELATION = re.compile(r"\b(?:without|instead of|except|compare|differ from)\b")


@dataclass(frozen=True)
class Route:
    intent: str
    query: str | None = None
    service: str | None = None
    analytics: MetricRequest | None = None


def _services(query: str) -> list[str]:
    return [service for service in SERVICES if re.search(rf"\b{service}\b", query)]


def classify(question: str) -> Route:
    """Route to an approved operation, document search, or explicit abstention."""
    normalized = " ".join(question.lower().split())
    clauses = COMBINE.split(normalized, maxsplit=1)
    matched = [
        [key for key, pattern in METRIC_PATTERNS.items() if re.search(pattern, clause)]
        for clause in clauses
    ]
    if sum(map(len, matched)) > 1:
        return Route("unsupported")
    if not any(matched):
        if UNSUPPORTED_RELATION.search(normalized) or re.search(
            r"\b(?:how many|average|median|total|p\d\d|sum of|count of|compare|differ from)\b",
            normalized,
        ):
            return Route("unsupported")
        names = _services(normalized)
        return Route("document", normalized, names[0] if len(names) == 1 else None)
    index = next(i for i, keys in enumerate(matched) if keys)
    clause, metric = clauses[index], matched[index][0]
    names = _services(clause)
    sev = re.findall(r"\bsev[0-9]+\b", clause)
    env = re.findall(r"\b(?:production|staging)\b", clause)
    month = MONTH.search(clause)
    rest = MONTH.sub("", clause, count=1)
    if (
        len(names) > 1
        or len(sev) > 1
        or len(env) > 1
        or UNSUPPORTED.search(clause)
        or DATE_WORD.search(rest)
        or (
            sev
            and (
                metric not in {"incident_count", "downtime"}
                or sev[0] not in {"sev1", "sev2", "sev3", "sev4"}
            )
        )
        or ((env or "asset" in clause and month) and metric != "asset_count")
        or (month and metric == "asset_count")
        or not _known_scope(rest)
    ):
        return Route("unsupported")
    start = end = None
    if month:
        ordinal = [m.lower() for m in calendar.month_name].index(month[1])
        year = int(month[2])
        start = date(year, ordinal, 1).isoformat()
        end = date(year + ordinal // 12, ordinal % 12 + 1, 1).isoformat()
    request = MetricRequest(
        metric,
        names[0] if names else None,
        sev[0] if sev else None,
        start,
        end,
        env[0] if env else None,
    )
    if len(clauses) == 1:
        return Route("analytics", analytics=request)
    query = clauses[1 - index]
    if UNSUPPORTED_RELATION.search(query):
        return Route("unsupported")
    document_services = _services(query)
    service = document_services[0] if len(document_services) == 1 else request.service
    return Route("combined", query, service, request)


def _known_scope(clause: str) -> bool:
    """Reject unknown qualifiers rather than silently dropping analytics filters."""
    neutral = {
        "what",
        "was",
        "were",
        "are",
        "is",
        "the",
        "a",
        "an",
        "of",
        "for",
        "in",
        "all",
        "across",
        "service",
        "services",
        "how",
        "many",
        "much",
        "did",
        "has",
        "had",
        "have",
        "there",
        "registered",
        "recorded",
        "log",
        "logged",
        "reported",
        "report",
        "observe",
        "observed",
        "show",
        "give",
        "me",
        "please",
        "number",
        "total",
        "sum",
        "count",
        "average",
        "mean",
        "latency",
        "downtime",
        "incident",
        "incidents",
        "request",
        "requests",
        "assets",
        "asset",
        "ms",
        "minutes",
        "production",
        "staging",
        "sev1",
        "sev2",
        "sev3",
        "sev4",
        "overall",
        "observations",
        "snapshot",
        "its",
        "and",
        *SERVICES,
    }
    return bool(re.fullmatch(r"[\w ?.,-]+", clause)) and set(re.findall(r"\w+", clause)) <= neutral
