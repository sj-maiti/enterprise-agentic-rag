"""Corpus-based local vectors, BM25 fusion and evidence relevance checks."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Protocol

from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from enterprise_rag.ingestion import Chunk
from enterprise_rag.security import suspicious
from enterprise_rag.store import active_chunks
from enterprise_rag.synthetic import SERVICES

STOP = ENGLISH_STOP_WORDS | {
    "procedur",
    "sop",
    "runbook",
    "guide",
    "troubleshoot",
    "step",
    "process",
    "accord",
    "explain",
    "combin",
    "summarize",
    "report",
    "me",
    "work",
    "chang",
    "say",
}
ALIASES = {
    "renew": "rotation",
    "renewal": "rotation",
    "rotate": "rotation",
    "tls": "certificate",
    "outdated": "stale",
    "obsolete": "stale",
    "replay": "replay",
    "rerun": "replay",
    "rollback": "rollback",
    "revert": "rollback",
    "recovery": "recover",
    "first": "",
    "please": "",
    "does": "",
}


def terms(text: str) -> list[str]:
    """Normalize domain aliases and inflections shared by search strategies."""
    output = []
    for word in re.findall(r"[a-z0-9]+(?:-[0-9]+)?", text.lower()):
        word = ALIASES.get(word, word)
        if len(word) > 5:
            word = re.sub(r"(ing|ed|es|s)\Z", "", word)
        if len(word) > 4:
            word = word.removesuffix("e")
        if word and word not in STOP:
            output.append(word)
    return output


SCOPE_TERMS = frozenset(
    terms("private database credentials password token authorization production staging")
)


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float


class Retriever(Protocol):
    def search(
        self,
        query: str,
        k: int,
        service: str | None,
        strategy: str,
        deadline: float,
    ) -> list[Hit]: ...


def evidence_matches(query: str, text: str) -> bool:
    """Require topical corroboration and screen risky instructions."""
    query_terms = set(terms(query)) - set(SERVICES) - {"triag", "lookup"}
    evidence_terms = set(terms(text))
    overlap = query_terms & evidence_terms
    return (
        not suspicious(text)
        and bool(query_terms)
        and (query_terms & SCOPE_TERMS) <= evidence_terms
        and len(overlap) / len(query_terms) >= 0.60
    )


class LocalIndex:
    """Cache a fitted index by the last committed ledger revision."""

    def __init__(self, state: Path) -> None:
        self.state = state
        self._epoch = -1
        self._index = _Ranker(())
        self._lock = Lock()

    def search(
        self,
        query: str,
        k: int,
        service: str | None,
        strategy: str,
        deadline: float,
    ) -> list[Hit]:
        if (
            not 1 <= k <= 100
            or service not in {None, *SERVICES, "shared"}
            or strategy not in {"semantic", "hybrid", "rerank"}
        ):
            raise ValueError("Invalid retrieval arguments")
        remaining = deadline - monotonic()
        if remaining <= 0 or not self._lock.acquire(timeout=remaining):
            raise TimeoutError("Retrieval deadline exceeded")
        try:
            epoch, records = active_chunks(self.state, self._epoch)
            if epoch != self._epoch:
                self._index = _Ranker(records)
                self._epoch = epoch
            index = self._index
        finally:
            self._lock.release()
        if monotonic() >= deadline:
            raise TimeoutError("Retrieval deadline exceeded")
        results = index.rank(query, k, service, strategy)
        if monotonic() >= deadline:
            raise TimeoutError("Retrieval deadline exceeded")
        return results


class _Ranker:
    def __init__(self, chunks: tuple[Chunk, ...]) -> None:
        self.chunks = chunks
        self.tokens = [
            terms(chunk.path.rsplit("/", 1)[-1].rsplit(".", 1)[0] + " " + chunk.text)
            for chunk in chunks
        ]
        self.counts = [Counter(tokens) for tokens in self.tokens]
        self.df = Counter(term for counter in self.counts for term in counter)
        self.average = sum(map(len, self.tokens)) / len(chunks) if chunks else 0
        self.vectorizer = None
        self.svd = None
        if not self.df:
            return
        self.vectorizer = TfidfVectorizer(
            tokenizer=str.split, token_pattern=None, lowercase=False, sublinear_tf=True
        )
        matrix = self.vectorizer.fit_transform([" ".join(tokens) for tokens in self.tokens])
        dimensions = min(16, len(chunks) - 1, matrix.shape[1] - 1)
        if dimensions >= 2:
            self.svd = TruncatedSVD(n_components=dimensions, random_state=17)
            self.matrix = self.svd.fit_transform(matrix)
        else:
            self.matrix = matrix

    def rank(self, query: str, k: int, service: str | None, strategy: str) -> list[Hit]:
        q = terms(query)
        if not q or self.vectorizer is None:
            return []
        candidates = [
            i
            for i, chunk in enumerate(self.chunks)
            if service is None or chunk.service in {service, "shared"}
        ]
        query_vector = self.vectorizer.transform([" ".join(q)])
        if self.svd is not None:
            query_vector = self.svd.transform(query_vector)
        scores = cosine_similarity(query_vector, self.matrix)[0]
        semantic = sorted(
            (i for i in candidates if scores[i] > 1e-8),
            key=lambda i: (-scores[i], self.chunks[i].chunk_id),
        )
        if strategy == "semantic":
            return self._hits(semantic, scores, k)
        bm25 = {i: self._bm25(q, i) for i in candidates}
        lexical = sorted(
            (i for i in candidates if bm25[i] > 0),
            key=lambda i: (-bm25[i], self.chunks[i].chunk_id),
        )
        fusion: dict[int, float] = {}
        for ordering in (semantic, lexical):
            for rank, i in enumerate(ordering[: max(20, k)], start=1):
                fusion[i] = fusion.get(i, 0.0) + 1 / (20 + rank)
        if strategy == "rerank":
            rerank = set(sorted(fusion, key=fusion.get, reverse=True)[: max(8, k)])
            for i in rerank:
                fusion[i] += proximity(q, self.tokens[i])
        ranked = sorted(fusion, key=lambda i: (-fusion[i], self.chunks[i].chunk_id))
        return self._hits(ranked, fusion, k)

    def _bm25(self, query: list[str], i: int) -> float:
        counts = self.counts[i]
        norm = 1.2 * (0.25 + 0.75 * len(self.tokens[i]) / self.average)
        score = 0.0
        for term in set(query).intersection(counts):
            freq = counts[term]
            inv = math.log1p((len(self.chunks) - self.df[term] + 0.5) / (self.df[term] + 0.5))
            score += inv * freq * 2.2 / (freq + norm)
        return score

    def _hits(self, ranking: list[int], scores, k: int) -> list[Hit]:
        hits, seen = [], set()
        for i in ranking:
            chunk = self.chunks[i]
            if chunk.text in seen:
                continue
            seen.add(chunk.text)
            hits.append(Hit(chunk, float(scores[i])))
            if len(hits) == k:
                break
        return hits


def proximity(query: list[str], tokens: list[str]) -> float:
    """Reward query coverage and local adjacency within a candidate."""
    if not query:
        return 0.0
    common = len(set(query).intersection(tokens)) / len(set(query))
    adjacency = len(
        set(zip(query, query[1:], strict=False)).intersection(zip(tokens, tokens[1:], strict=False))
    )
    return 0.04 * common + 0.005 * adjacency
