"""Deterministic retrieval core; no configuration, persistence or model imports."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime
import hashlib
import json
import math
import re
from typing import Any, Iterable, Mapping, Sequence
import unicodedata

TOKENIZER_VERSION = "ascii-cjk-bigram-subject-v2"
FIELDS = {
    "l1": ("content",),
    "profiles": ("subject", "category", "key", "value"),
    "facts": ("subject", "predicate", "object", "fact_type"),
    "events": ("subject", "action", "object", "time_hint"),
    "summaries": ("content", "summary_type"),
}
SOURCES = dict(zip(FIELDS, ("l1_episodic", "l2_profile", "l2_fact", "l2_event", "l2_summary")))
GENERIC_ENTITIES = frozenset({
    "i", "me", "my", "myself", "you", "your", "yourself", "he", "she",
    "it", "they", "them", "we", "us", "his", "her", "their", "our",
    "user", "the user", "assistant", "the assistant", "agent", "human",
    "@owner", "owner", "person", "someone", "everyone", "people", "none", "null",
    "我", "你", "您", "他", "她", "它", "我们", "你们", "他们",
    "用户", "助手", "助理", "智能体", "本人", "对方", "某人", "大家",
})


def tokenize(text: str) -> list[str]:
    lower = text.lower()
    terms = re.findall(r"[a-z0-9_]+", lower)
    for run in re.findall(r"[\u4e00-\u9fff]+", lower):
        terms.extend(run[i:i + 2] for i in range(len(run) - 1))
    return terms


def normalize_entity(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def entity_terms(text: str) -> list[str]:
    # Single CJK characters are allowed here (BM25 itself remains bigram-only).
    normalized = normalize_entity(text)
    return sorted(set(tokenize(normalized)) | set(re.findall(r"[\u4e00-\u9fff]", normalized)))


def entities_of(kind: str, record: Mapping[str, Any]) -> tuple[str, ...]:
    # Objects keep the established deterministic entity matching. Attribution
    # of a subject is public only when V2 explicitly verified a named subject.
    names: tuple[str, ...] = ("object",) if kind == "facts" else ()
    if kind in {"profiles", "facts", "events"} and record.get("subject_kind") == "named":
        names = ("subject", *names)
    entities = {normalize_entity(str(record[name])) for name in names if record.get(name)}
    return tuple(sorted(e for e in entities if e not in GENERIC_ENTITIES and entity_terms(e)))


def entity_coverage(query: str, entities: Sequence[str]) -> float:
    normalized = normalize_entity(query)
    count = 0
    for entity in entities:
        # Unicode word boundaries protect Latin names embedded in larger words.
        pattern = re.escape(entity)
        if entity[0].isascii() and (entity[0].isalnum() or entity[0] == "_"):
            pattern = r"(?<!\w)" + pattern
        if entity[-1].isascii() and (entity[-1].isalnum() or entity[-1] == "_"):
            pattern += r"(?!\w)"
        count += bool(re.search(pattern, normalized))
    return count / len(entities) if entities else 0.0


@dataclass(frozen=True, slots=True)
class Document:
    key: str
    kind: str
    record_id: int | str
    scope: tuple[Any, ...]
    content: str
    fields: tuple[tuple[str, str], ...]
    source_ids: frozenset[int] = field(default_factory=frozenset)
    vector_id: str | None = None
    entities: tuple[str, ...] = ()
    created_at: datetime | None = None
    session_id: str | None = None

    @property
    def text(self) -> str:
        return " ".join(value for _, value in self.fields)


def eligible(kind: str, row: Mapping[str, Any]) -> bool:
    return not row.get("is_archived", False) if kind == "l1" else (
        row.get("status", "active") == "active" if kind in ("profiles", "facts") else True
    )


def make_document(kind: str, row: Mapping[str, Any]) -> Document:
    fields = tuple((f, str(row[f])) for f in FIELDS[kind] if row.get(f) not in (None, ""))
    rid = int(row["id"])
    return Document(
        key=f"{kind}:{rid:012d}", kind=kind, record_id=rid,
        scope=tuple(row.get(f) for f in ("tenant_id", "user_id", "agent_id", "namespace")),
        content=str(row["content"]) if kind in ("l1", "summaries") else "\n".join(f"{f}: {v}" for f, v in fields),
        fields=fields, source_ids=frozenset([rid] if kind == "l1" else row.get("source_l1_ids", [])),
        vector_id=row.get("vector_id"), entities=entities_of(kind, row),
        created_at=row.get("created_at") or row.get("last_verified_at"),
        session_id=row.get("session_id"),
    )


def search_digest(doc: Document) -> str:
    data = (TOKENIZER_VERSION, doc.kind, doc.scope, doc.fields, doc.entities)
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


class BM25:
    """Exact reference scorer: document TF, positive IDF, unique query terms."""

    def __init__(self, texts: Iterable[str]):
        counts = [Counter(tokenize(t)) for t in texts]
        self.n = len(counts)
        lengths = [sum(c.values()) for c in counts]
        avg = sum(lengths) / self.n if self.n else 0.0
        norms = [1.2 * (1 - .75 + .75 * dl / (avg or 1.0)) for dl in lengths]
        postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, counts_i in enumerate(counts):
            for term, tf in counts_i.items():
                postings[term].append((i, tf))
        self.postings = {}
        for term, hits in postings.items():
            idf = math.log(1 + (self.n - len(hits) + .5) / (len(hits) + .5))
            self.postings[term] = [(i, idf * tf * (1.2 + 1) / (tf + norms[i])) for i, tf in hits]

    def score(self, query: str) -> list[float]:
        scores = [0.0] * self.n
        for term in sorted(set(tokenize(query))):
            for i, value in self.postings.get(term, ()):
                scores[i] += value
        return scores


def lexical_rank(docs: Sequence[Document], query: str, limit: int) -> list[tuple[Document, float]]:
    scores = BM25(d.text for d in docs).score(query)
    return sorted(((d, s) for d, s in zip(docs, scores) if s > 0), key=lambda x: (-x[1], x[0].key))[:limit]


def rrf(routes: Sequence[Sequence[tuple[Document, float]]], constant: int = 10) -> list[tuple[Document, float]]:
    scores: dict[str, float] = defaultdict(float)
    documents = {}
    for route in routes:
        seen = set()
        rank = 0
        for doc, _ in route:
            if doc.key in seen:
                continue
            seen.add(doc.key)
            rank += 1
            scores[doc.key] += 1.0 / (constant + rank)
            documents[doc.key] = doc
    return sorted(((documents[k], s) for k, s in scores.items()), key=lambda x: (-x[1], x[0].kind == "l0", x[0].key))


def select_results(
    ranked: Sequence[tuple[Document, float]], top_k: int, max_chars: int, overlap: bool,
) -> tuple[list[tuple[Document, float]], int]:
    """Whole records, exact dedup; provenance of discarded records never merges."""
    remaining = list(ranked)
    maximum = max((s for _, s in remaining), default=1.0) or 1.0
    remaining = [(d, s / maximum) for d, s in remaining]
    selected: list[tuple[Document, float]] = []
    used_keys: set[str] = set()
    used_text: set[str] = set()
    chars = skipped = 0
    while remaining and len(selected) < top_k:
        def adjusted(item: tuple[Document, float]) -> tuple[float, bool, str]:
            doc, score = item
            penalty = 0.0
            if overlap:
                for prev, _ in selected:
                    union = doc.source_ids | prev.source_ids
                    penalty = max(penalty, len(doc.source_ids & prev.source_ids) / len(union) if union else 0.0)
            return (- (score - .15 * penalty), doc.kind == "l0", doc.key)
        best = min(range(len(remaining)), key=lambda i: adjusted(remaining[i]))
        doc, score = remaining.pop(best)
        if doc.key in used_keys or doc.content in used_text:
            continue
        extra = len(doc.content) + (2 if selected else 0)
        if chars + extra > max_chars:
            skipped += 1
            continue
        selected.append((doc, -adjusted((doc, score))[0]))
        used_keys.add(doc.key)
        used_text.add(doc.content)
        chars += extra
    return selected, skipped


def rank_hybrid(
    l1_vector: Sequence[tuple[Document, float]], l1_bm25: Sequence[tuple[Document, float]],
    l2_bm25: Sequence[tuple[Document, float]] = (), l2_vector: Sequence[tuple[Document, float]] = (),
    entities: Sequence[tuple[Document, float]] = (), l0: Sequence[tuple[Document, float]] = (),
    *, mode: str = "hybrid", candidate_k: int = 64, constant: int = 10,
) -> list[tuple[Document, float]]:
    routes = [list(l1_vector)[:candidate_k], list(l1_bm25)[:candidate_k]]
    if mode == "hybrid":
        l2 = rrf([list(l2_bm25)[:candidate_k], list(l2_vector)[:candidate_k], list(entities)[:candidate_k]], constant)[:candidate_k]
        routes.extend([l2, list(l0)[:candidate_k]])
    return rrf(routes, constant)


def with_score_content(doc: Document, **changes: Any) -> Document:
    return replace(doc, **changes)
