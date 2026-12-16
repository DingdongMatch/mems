"""Evaluate L2 types against frozen, partition-local candidate lists without network I/O."""

from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from mems.domain.services.retrieval import (
    SOURCE_MODES,
    Document,
    normalize_entity,
    rank_hybrid,
    select_results,
)

KINDS = frozenset({"summaries", "facts", "events", "profiles"})


def evaluate(
    rows: Iterable[dict],
    *,
    top_k: int = 8,
    candidate_k: int = 64,
    constant: int = 10,
    budget: int = 32000,
    mode: str = "source_hybrid",
) -> dict:
    """Remove types from all three L2 routes, keeping the original pool and entity weights."""
    if mode not in SOURCE_MODES:
        raise ValueError("Expected a source-based retrieval mode")
    if min(top_k, candidate_k, constant, budget) < 1:
        raise ValueError("All retrieval parameters must be positive")
    variants = {"full": KINDS, "l1_only": frozenset()}
    for kind in sorted(KINDS):
        variants["only_" + kind] = frozenset([kind])
        variants["without_" + kind] = KINDS - {kind}
    totals = {name: Counter() for name in variants}
    direct = {
        kind: Counter(slots=0, hit_questions=0, exclusive_questions=0) for kind in sorted(KINDS)
    }
    seen = set()
    for row in rows:
        qid = row["id"]
        gold = set(row["evidence"])
        if not gold or qid in seen:
            raise ValueError("Expected unique question IDs and nonempty evidence")
        seen.add(qid)
        query = row.get("query", "")
        if mode == "subject_hybrid" and not query.strip():
            raise ValueError("Subject comparison requires query text")
        docs = {}
        for key, d in row["documents"].items():
            kind, rid = d["kind"], d["id"]
            if kind not in KINDS | {"l1"} or key != f"{kind}:{rid:012d}":
                raise ValueError("Invalid document reference")
            sources = frozenset(d["source_l1_ids"])
            if kind == "l1" and sources != {rid}:
                raise ValueError("Invalid L1 provenance")
            if (
                mode == "subject_hybrid"
                and kind in {"facts", "events", "profiles"}
                and "named_subject" not in d
            ):
                raise ValueError("Supply named_subject or explicit null for structured knowledge")
            subject = d.get("named_subject")
            if subject is not None and (
                kind not in {"facts", "events", "profiles"} or not subject.strip()
            ):
                raise ValueError("Invalid named_subject")
            docs[key] = Document(
                key,
                kind,
                rid,
                (qid,),
                d["content"],
                (),
                sources,
                named_subject=normalize_entity(subject) if subject else None,
            )

        def route(name: str) -> list[tuple[Document, float]]:
            keys = row[name]
            if len(set(keys)) != len(keys):
                raise ValueError("Duplicate route entry")
            result = []
            for key in keys:
                doc = docs[key]
                if (doc.kind == "l1") != name.startswith("l1_"):
                    raise ValueError("Wrong document layer")
                weight = row["entity_weights"][key] if name == "entities" else 1.0
                if not 0 < weight <= 1:
                    raise ValueError("Invalid entity weight")
                result.append((doc, weight))
            return result

        l1 = [route("l1_vector"), route("l1_bm25")]
        l2 = [route("l2_bm25"), route("l2_vector"), route("entities")]
        limit = max(candidate_k, top_k)
        for name, kinds in variants.items():
            filtered = [[(d, w) for d, w in channel[:limit] if d.kind in kinds] for channel in l2]
            ranked = rank_hybrid(
                *l1,
                *filtered,
                mode=mode,
                query=query,
                max_chars=budget,
                candidate_k=limit,
                constant=constant,
                top_k=top_k,
            )
            selected, _ = select_results(ranked, top_k, budget, True)
            hits = set()
            for rank, (doc, _) in enumerate(selected, 1):
                if not hits and gold & doc.source_ids:
                    totals[name]["mrr"] += 1 / rank
                hits.update(gold & doc.source_ids)
            totals[name]["recall"] += len(hits) / len(gold)
            totals[name]["any"] += bool(hits)
            totals[name]["all"] += hits == gold
            if name == "full":
                for kind, counts in direct.items():
                    own, other = set(), set()
                    for doc, _ in selected:
                        counts["slots"] += doc.kind == kind
                        (own if doc.kind == kind else other).update(doc.source_ids)
                    counts["hit_questions"] += bool(gold & own)
                    counts["exclusive_questions"] += bool((gold & own) - other)
    if not seen:
        raise ValueError("No questions")
    metrics = {
        name: {k: values[k] / len(seen) for k in ("recall", "any", "all", "mrr")}
        for name, values in totals.items()
    }
    return {
        "questions": len(seen),
        "mode": mode,
        "top_k": top_k,
        "candidate_k": max(candidate_k, top_k),
        "constant": constant,
        "budget": budget,
        "metrics": metrics,
        "direct": direct,
        "marginal_recall": {
            kind: metrics["full"]["recall"] - metrics["without_" + kind]["recall"]
            for kind in sorted(KINDS)
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Frozen JSONL or JSONL.gz, one question per line")
    parser.add_argument("--mode", choices=sorted(SOURCE_MODES), default="source_hybrid")
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--candidate-k", type=int, default=64)
    parser.add_argument("--constant", type=int, default=10)
    parser.add_argument("--budget", type=int, default=32000)
    args = parser.parse_args()
    opener = gzip.open if args.input.suffix == ".gz" else open
    with opener(args.input, "rt", encoding="utf-8") as stream:
        result = evaluate(
            map(json.loads, stream),
            top_k=args.top_k,
            mode=args.mode,
            candidate_k=args.candidate_k,
            constant=args.constant,
            budget=args.budget,
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
