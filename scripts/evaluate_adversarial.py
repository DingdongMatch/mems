"""Compare two scored LoCoMo runs by adversarial edit, without network or storage access."""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from statistics import mean

Key = tuple[str, int]


def _speaker(question: str, names: list[str]) -> str | None:
    matches = {n for n in names if n and re.search(rf"\b{re.escape(n)}\b", question, re.I)}
    return next(iter(matches)) if len(matches) == 1 else None


def _changed_terms(before: str, after: str) -> set[str]:
    a, b = (re.findall(r"\w+", s.casefold()) for s in (before, after))
    terms = set()
    for op, start, end, new_start, new_end in SequenceMatcher(None, a, b).get_opcodes():
        if op != "equal":
            terms.update(a[start:end] + b[new_start:new_end])
    return terms


def _conditions(before: str, after: str) -> list[str]:
    # Descriptive English slices only. They may overlap and must never affect retrieval.
    terms = _changed_terms(before, after)
    if not terms:
        return ["unchanged"]
    markers = {
        "time": set(
            (
                "yesterday today tomorrow week month year last next thanksgiving halloween "
                "january february march april may june july august september october november december"
            ).split()
        ),
        "medium": set(
            (
                "book movie novella screenplay television youtube painting photography "
                "sculpture sculpting drawings music canvas writing"
            ).split()
        ),
        "action": set(
            (
                "appreciate criticize hate enjoy explore avoid reading watching writing coding "
                "supports opposes buy release start quit helped hindered share keep restoring "
                "destroying stimulates numbs listening surf climbing"
            ).split()
        ),
    }
    labels = [name for name, words in markers.items() if terms & words]
    if "time" not in labels and any(re.fullmatch(r"(?:19|20)\d\d", t) for t in terms):
        labels.append("time")
    return labels or ["other"]


def pair_questions(samples: list[dict]) -> dict[Key, tuple[str, Key | None, list[str]]]:
    """Pair by conversation, original answer and evidence. Keep unmatched questions visible."""
    pairs = {}
    for sample in samples:
        sid = sample["sample_id"]
        conv = sample["conversation"]
        names = [conv["speaker_a"], conv["speaker_b"]]
        questions = sample["qa"]
        originals: dict[tuple[str, frozenset], list[int]] = defaultdict(list)
        for i, qa in enumerate(questions):
            if qa["category"] != 5 and qa.get("evidence"):
                originals[str(qa["answer"]).strip().casefold(), frozenset(qa["evidence"])].append(i)
        for i, qa in enumerate(questions):
            if qa["category"] != 5:
                continue
            distractor = (
                str(qa.get("answer") or qa.get("adversarial_answer", "")).strip().casefold()
            )
            candidates = originals.get((distractor, frozenset(qa.get("evidence") or [])), [])
            question = qa["question"]
            best = max(
                candidates,
                default=None,
                key=lambda j: SequenceMatcher(None, question, questions[j]["question"]).ratio(),
            )
            label, slices = "unclassified", []
            if best is not None:
                original = questions[best]["question"]
                source, target = _speaker(original, names), _speaker(question, names)
                if source and target:
                    label = "person_swap" if source != target else "same_person"
                    if source == target:
                        slices = _conditions(original, question)
            pairs[sid, i] = label, (sid, best) if best is not None else None, slices
    return pairs


def _scores(samples: list[dict], rows: list[dict]) -> dict[Key, float]:
    expected = {(s["sample_id"], i): q for s in samples for i, q in enumerate(s["qa"])}
    scores = {}
    for row in rows:
        key = row["sample_id"], row["qa_index"]
        qa = expected.get(key)
        if key in scores or qa is None or any(row[f] != qa[f] for f in ("question", "category")):
            raise ValueError(f"Duplicate or mismatched question {key}")
        if row.get("answer_missing") or row.get("retrieval_missing"):
            raise ValueError(f"Incomplete run at {key}")
        score = row["score"]
        if not 0 <= score <= 1 or (qa["category"] == 5 and score not in (0, 1)):
            raise ValueError(f"Invalid score at {key}")
        scores[key] = score
    if scores.keys() != expected.keys():
        raise ValueError("Incomplete question set")
    return scores


def evaluate(samples: list[dict], before: list[dict], after: list[dict]) -> dict:
    a, b = _scores(samples, before), _scores(samples, after)
    pairs = pair_questions(samples)
    groups: dict[str, list[Key]] = defaultdict(list)
    for key, (category, _, tags) in pairs.items():
        groups["all"].append(key)
        groups[category].append(key)
        if category == "same_person" and "unchanged" not in tags:
            groups["condition_swap"].append(key)
        for tag in tags:
            groups["same_person." + tag].append(key)
    result = {}
    for name, keys in groups.items():
        originals = [pairs[k][1] for k in keys if pairs[k][1] is not None]
        result[name] = {
            "count": len(keys),
            "accuracy": [mean(bank[k] for k in keys) for bank in (a, b)],
            "improved": sum(a[k] < b[k] for k in keys),
            "regressed": sum(a[k] > b[k] for k in keys),
            "matched": len(originals),
            "paired_f1": [mean(bank[k] for k in originals) for bank in (a, b)]
            if originals
            else None,
        }
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    inputs = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in (args.dataset, args.baseline, args.candidate)
    ]
    print(json.dumps(evaluate(*inputs), indent=2))


if __name__ == "__main__":
    main()
