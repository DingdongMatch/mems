import gzip
import json
import sys

import pytest

from scripts.evaluate_l2 import KINDS, evaluate, main


def row(kind="summaries"):
    a, b, k = "l1:000000000001", "l1:000000000002", kind + ":000000000003"
    return {
        "id": "group/1",
        "evidence": [2],
        "documents": {
            a: {"kind": "l1", "id": 1, "content": "A", "source_l1_ids": [1]},
            b: {"kind": "l1", "id": 2, "content": "B", "source_l1_ids": [2]},
            k: {"kind": kind, "id": 3, "content": "C", "source_l1_ids": [2]},
        },
        "l1_bm25": [a, b],
        "l1_vector": [a, b],
        "l2_bm25": [],
        "l2_vector": [k],
        "entities": [],
        "entity_weights": {},
    }


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_ablation_measures_source_support_without_a_direct_hit(kind):
    result = evaluate([row(kind)], top_k=1)
    assert result["metrics"]["full"]["recall"] == 1
    assert result["metrics"]["only_" + kind]["recall"] == 1
    assert result["metrics"]["l1_only"]["recall"] == 0
    assert result["metrics"]["without_" + kind]["recall"] == 0
    assert result["marginal_recall"][kind] == 1
    assert result["direct"][kind]["slots"] == 0


def test_direct_hit_counts_are_not_added_to_other_source_hits(tmp_path, monkeypatch, capsys):
    question = row()
    question["l1_bm25"] = question["l1_vector"] = []
    question["evidence"] = [2, 2, 9]
    path = tmp_path / "candidates.jsonl.gz"
    with gzip.open(path, "wt") as stream:
        stream.write(json.dumps(question) + "\n")
    monkeypatch.setattr(sys, "argv", ["evaluate_l2.py", str(path)])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["metrics"]["full"] == {"recall": 0.5, "any": 1, "all": 0, "mrr": 1}
    assert result["direct"]["summaries"] == {
        "slots": 1,
        "exclusive_questions": 1,
        "hit_questions": 1,
    }
    result = evaluate([row()])
    assert result["direct"]["summaries"]["hit_questions"] == 1
    assert result["direct"]["summaries"]["exclusive_questions"] == 0


def test_invalid_fixtures_fail_instead_of_silently_changing_denominator():
    with pytest.raises(ValueError, match="unique question"):
        evaluate([row(), row()])
    with pytest.raises(ValueError, match="nonempty evidence"):
        evaluate([{**row(), "evidence": []}])
    with pytest.raises(ValueError, match="Wrong document layer"):
        evaluate([{**row(), "l1_bm25": row()["l2_vector"]}])


def test_evaluate_subject_mode_requires_explicit_attribution_metadata():
    item = row("facts")
    with pytest.raises(ValueError, match="query text"):
        evaluate([item], mode="subject_hybrid")
    item["query"] = "Where did Alice go?"
    with pytest.raises(ValueError, match="named_subject"):
        evaluate([item], mode="subject_hybrid")
    item["documents"][item["l2_vector"][0]]["named_subject"] = None
    assert (
        evaluate([item], mode="subject_hybrid")["metrics"]
        == evaluate([item], mode="protected_hybrid")["metrics"]
    )
