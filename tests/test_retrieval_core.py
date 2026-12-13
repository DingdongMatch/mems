from __future__ import annotations

from dataclasses import replace

from mems.domain.services.retrieval import (
    BM25,
    entity_coverage,
    make_document,
    rank_hybrid,
    rrf,
    select_results,
    tokenize,
)


def doc(rid=1, text="hello", kind="l1", **values):
    return make_document(kind, {"id": rid, "content": text, **values})


def test_tokenization_and_exact_bm25():
    assert tokenize("Rust RUST_a 中文，中英") == ["rust", "rust_a", "中文", "中英"]
    assert tokenize("中 文") == []
    bm = BM25(["a a b", "b", ""])
    assert bm.score("a a") == bm.score("a")
    assert bm.score("missing") == [0, 0, 0]
    assert BM25([]).score("x") == []
    assert BM25(["", "😀"]).score("x") == [0, 0]


def test_rrf_unique_and_stable_and_hierarchical():
    a, b, c = doc(1), doc(2, "two"), doc(3, "three")
    assert [d.key for d, _ in rrf([[(b, 99), (b, 98), (a, 0)], [(a, 1)]])] == [a.key, b.key]
    assert [d.key for d, _ in rrf([[(b, 1)], [(a, 1)]])] == [a.key, b.key]
    l2 = doc(4, "summary", "summaries")
    ranked = rank_hybrid([(a, 1)], [(b, 1)], [(l2, 1)], [(l2, 1)], [(l2, 1)])
    assert len({round(s, 12) for _, s in ranked}) == 1
    assert {d.key for d, _ in rank_hybrid([(a, 1)], [], [(c, 1)], mode="l1_hybrid")} == {a.key}


def test_dedup_does_not_merge_provenance_or_remove_complements():
    a = doc(1, "one")
    duplicate = replace(doc(2, "one"), source_ids=frozenset([99]))
    complementary = replace(doc(3, "two"), source_ids=a.source_ids)
    selected, _ = select_results([(a, 3), (duplicate, 2), (complementary, 1)], 5, 100, True)
    assert [d.content for d, _ in selected] == ["one", "two"]
    assert selected[0][0].source_ids == {1}
    assert len(selected) == 2


def test_whole_record_budget_unicode_and_separator():
    a, b, c = doc(1, "too long"), doc(2, "😀中"), doc(3, "ab")
    selected, skipped = select_results([(a, 3), (b, 2), (c, 1)], 3, 6, False)
    assert [d.content for d, _ in selected] == ["😀中", "ab"]
    assert skipped == 1
    assert len("\n\n".join(d.content for d, _ in selected)) == 6
    assert select_results([(a, 1)], 1, 2, False) == ([], 1)


def test_entity_boundaries_generic_and_event_time():
    event = make_document("events", {"id": 1, "subject_kind": "named", "subject": "  Ann  Lee ", "action": "met", "object": "team", "time_hint": "2024年3月"})
    assert "time_hint: 2024年3月" in event.content
    assert entity_coverage("Did ANN   Lee go?", event.entities) == 1
    assert entity_coverage("Joann Lee", event.entities) == 0
    assert entity_coverage("ann leeway", event.entities) == 0
    assert entity_coverage("张三去哪里", ("张三",)) == 1
    assert make_document("events", {"id": 2, "subject": "User"}).entities == ()
    assert make_document("facts", {"id": 2, "subject": "用户", "object": "她"}).entities == ()
