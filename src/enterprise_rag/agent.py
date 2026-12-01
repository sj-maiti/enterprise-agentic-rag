"""Bounded orchestration, evidence verification and approved answer formatting."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from time import monotonic, perf_counter
from typing import Literal, Protocol
from uuid import uuid4

from enterprise_rag.analytics import Analytics
from enterprise_rag.config import Settings
from enterprise_rag.retrieval import Retriever, evidence_matches
from enterprise_rag.routing import classify
from enterprise_rag.security import blocked_question, suspicious
from enterprise_rag.telemetry import Tracer

LOGGER = logging.getLogger(__name__)
ABSTENTION = "I don’t have enough verified evidence in the current knowledge base to answer."
Composition = Literal["none", "extractive", "model", "fallback"]


@dataclass(frozen=True)
class Evidence:
    id: str
    kind: str
    path: str
    version: int
    text: str
    locator: str


@dataclass(frozen=True)
class Answer:
    text: str
    status: str
    intent: str
    citations: tuple[Evidence, ...]
    retrieved: tuple[Evidence, ...]
    request_id: str
    latency_ms: float
    tool_calls: int
    model_tokens: int | None = None
    composition: Composition = "none"


class Composer(Protocol):
    def __call__(
        self,
        question: str,
        evidence: list[Evidence],
        deadline: float,
    ) -> tuple[str, int | None]: ...


def verified_claims(raw: str, evidence: list[Evidence]) -> list[tuple[str, Evidence]]:
    """Accept only authorized complete extractive passages bound to their citation."""
    if len(raw) > 24000:
        raise ValueError("Oversized answer")
    payload = json.loads(raw)
    if not isinstance(payload, list) or len(payload) > 5:
        raise ValueError("Invalid claims list")
    lookup = {item.id: item for item in evidence}
    claims, seen = [], set()
    for record in payload:
        if not isinstance(record, dict) or record.keys() != {"evidence_id", "quote"}:
            raise ValueError("Invalid claim fields")
        quote, key = record["quote"], record["evidence_id"]
        if not isinstance(key, str) or not isinstance(quote, str) or key not in lookup:
            raise ValueError("Unknown evidence ID")
        item = lookup[key]
        allowed = {item.text}
        if item.kind == "document":
            allowed.update(re.split(r"(?<=[.!?])\s+", item.text))
        if quote not in allowed or len(quote) < 20 or suspicious(quote) or (key, quote) in seen:
            raise ValueError("Claim does not match evidence")
        seen.add((key, quote))
        claims.append((quote, item))
    return claims


class Agent:
    """Execute a deterministic plan with an optional model for passage selection."""

    def __init__(
        self,
        settings: Settings,
        retriever: Retriever,
        analytics: Analytics,
        tracer: Tracer,
        composer: Composer | None = None,
    ) -> None:
        self.settings, self.retriever, self.analytics = settings, retriever, analytics
        self.tracer, self.composer = tracer, composer

    def ask(self, question: str) -> Answer:
        """Answer an operational question or explain that evidence is unavailable."""
        started = perf_counter()
        deadline = monotonic() + self.settings.timeout_seconds
        request_id = uuid4().hex
        with self.tracer.span("operational_qa", "CHAIN", request_id=request_id) as root:
            result = self._run(question, started, deadline, request_id)
            event = {
                "request_id": request_id,
                "status": result.status,
                "intent": result.intent,
                "tool_calls": result.tool_calls,
                "citations": len(result.citations),
                "latency_ms": result.latency_ms,
                "model_tokens": result.model_tokens,
                "composition": result.composition,
            }
            if root is not None:
                root.set_outputs(event)
            LOGGER.info("answer_completed", extra={"event": event})
            return result

    def _run(self, question: str, started: float, deadline: float, request_id: str) -> Answer:
        tool_calls, intent, tokens = 0, "unsupported", None
        retrieved: list[Evidence] = []

        def result(
            status: str,
            text: str = ABSTENTION,
            citations: tuple[Evidence, ...] = (),
            composition: Composition = "none",
        ) -> Answer:
            return Answer(
                text,
                status,
                intent,
                citations,
                tuple(retrieved),
                request_id,
                round(1000 * (perf_counter() - started), 2),
                tool_calls,
                tokens,
                composition,
            )

        if not isinstance(question, str) or not question.strip() or len(question) > 2000:
            return result("abstained")
        if blocked_question(question):
            intent = "blocked"
            return result("blocked", "This request is outside the approved operational tools.")
        with self.tracer.span("intent", "CHAIN") as span:
            route = classify(question)
            intent = route.intent
            if span is not None:
                span.set_outputs({"intent": intent})
        required = int(route.query is not None) + int(route.analytics is not None)
        if not required or required > self.settings.max_tool_calls:
            return result("abstained")
        evidence: list[Evidence] = []
        try:
            if route.query is not None:
                self._check_deadline(deadline)
                tool_calls += 1
                with self.tracer.span("document_retrieval", "RETRIEVER") as span:
                    hits = self.retriever.search(
                        route.query,
                        self.settings.top_k,
                        route.service,
                        self.settings.retrieval,
                        deadline,
                    )
                    for hit in hits:
                        chunk = hit.chunk
                        if evidence_matches(route.query, chunk.text):
                            retrieved.append(
                                Evidence(
                                    f"D{len(retrieved) + 1}",
                                    "document",
                                    chunk.path,
                                    chunk.version,
                                    chunk.text,
                                    f"page {chunk.page}, chunk {chunk.ordinal + 1}",
                                )
                            )
                    if span is not None:
                        span.set_outputs({"candidates": len(hits), "eligible": len(retrieved)})
                if not retrieved:
                    return result("abstained")
            if route.analytics is not None:
                self._check_deadline(deadline)
                tool_calls += 1
                with self.tracer.span("read_only_analytics", "TOOL") as span:
                    rows = self.analytics.run(route.analytics, deadline, request_id)
                    if span is not None:
                        span.set_outputs({"result_available": rows is not None})
                if rows is None:
                    return result("abstained")
                evidence.append(
                    Evidence("S1", "analytics", rows.path, rows.version, rows.answer, rows.metric)
                )
            for item in retrieved:
                if sum(len(source.text) for source in evidence) + len(item.text) <= (
                    self.settings.max_context_chars
                ):
                    evidence.append(item)
            if route.query and not any(item.kind == "document" for item in evidence):
                return result("abstained")
            self._check_deadline(deadline)
        except Exception as exc:
            LOGGER.warning(
                "tool_failed",
                extra={"event": {"request_id": request_id, "error_type": type(exc).__name__}},
            )
            return result("unavailable")

        defaults = [(item.text, item) for item in evidence[:required]]
        preferred = defaults
        composition: Composition = "extractive"
        if self.composer and monotonic() < deadline:
            with self.tracer.span("model_composition", "LLM") as span:
                try:
                    raw, tokens = self.composer(question, evidence, deadline)
                    claims = verified_claims(raw, evidence)
                    if not claims:
                        self._check_deadline(deadline)
                        if span is not None:
                            span.set_outputs({"status": "model_abstained", "tokens": tokens})
                        return result("abstained", composition="model")
                    if {item.kind for _, item in claims} != {item.kind for _, item in defaults}:
                        raise ValueError("Answer omits a required evidence type")
                    self._check_deadline(deadline)
                    preferred = claims
                    composition = "model"
                    model_status = "accepted"
                except Exception as exc:
                    composition = "fallback"
                    model_status = "fallback"
                    LOGGER.info(
                        "model_fallback",
                        extra={
                            "event": {"request_id": request_id, "error_type": type(exc).__name__}
                        },
                    )
                if span is not None:
                    span.set_outputs({"status": model_status, "tokens": tokens})
        if monotonic() >= deadline:
            return result("unavailable")
        citations = {item.id: item for _, item in preferred}
        text = "\n\n".join(f"{claim} [{item.id}]" for claim, item in preferred)
        return result("answered", text, tuple(citations.values()), composition)

    @staticmethod
    def _check_deadline(deadline: float) -> None:
        if monotonic() >= deadline:
            raise TimeoutError("Execution deadline exceeded")
