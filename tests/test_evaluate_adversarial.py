from copy import deepcopy

import pytest

from scripts.evaluate_adversarial import evaluate


def fixture():
    samples = [
        {
            "sample_id": "s",
            "conversation": {"speaker_a": "Ann", "speaker_b": "Bob"},
            "qa": [
                {
                    "category": 4,
                    "question": "What book did Ann read yesterday?",
                    "answer": "Dune",
                    "evidence": ["D1"],
                },
                *[
                    {
                        "category": 5,
                        "question": question,
                        "adversarial_answer": "Dune",
                        "evidence": ["D1"],
                    }
                    for question in (
                        "What book did Bob read yesterday?",
                        "What movie was Ann watching today?",
                        "Did Ann and Bob read a book?",
                        "What book did Ann read yesterday?",
                        "Did Joanna read a book?",
                    )
                ],
            ],
        }
    ]
    before = [dict(q, sample_id="s", qa_index=i, score=1) for i, q in enumerate(samples[0]["qa"])]
    return samples, before, deepcopy(before)


def test_adversarial_metrics_use_paired_scores_and_overlapping_condition_slices():
    samples, a, b = fixture()
    b[0]["score"] = 0.75
    b[1]["score"] = 0
    a[2]["score"] = 0
    result = evaluate(samples, a, list(reversed(b)))
    assert result["all"]["count"] == 5
    assert result["person_swap"]["paired_f1"] == [1, 0.75]
    assert result["person_swap"]["regressed"] == 1
    assert result["unclassified"]["count"] == 2
    assert result["same_person"]["count"] == 2
    assert result["condition_swap"]["count"] == 1
    for tag in ["time", "action", "medium"]:
        assert result["same_person." + tag]["improved"] == 1


def test_reject_mixed_scores_and_missing_or_duplicate_questions():
    samples, a, b = fixture()
    for bad in [
        b[:-1],
        b + [b[0]],
        [dict(b[0], question="different")] + b[1:],
        [dict(b[0], answer_missing=True)] + b[1:],
        b[:-1] + [dict(b[-1], score=0.5)],
    ]:
        with pytest.raises(ValueError):
            evaluate(samples, a, bad)
