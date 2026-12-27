from __future__ import annotations

from dataclasses import replace

from mems.domain.services.retrieval import (
    BM25,
    _supplement_key,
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
    scores = dict(ranked)
    assert scores[a] == scores[b] == 1 / 11
    assert scores[l2] == 2 / 11  # L2 direct-match protection adds one vote.
    assert {d.key for d, _ in rank_hybrid([(a, 1)], [], [(c, 1)])} == {a.key, c.key}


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


def test_source_hybrid_shares_the_strongest_vote_only_inside_scope():
    from mems.domain.services.retrieval import source_support

    a, b = doc(1), doc(2, 'second')
    summary = doc(3, 'summary', 'summaries', source_l1_ids=[1, 2, 2])
    event = doc(4, kind='events', action='met', source_l1_ids=[2])
    other = replace(event, scope=('other', None, None, None), key='other')
    route = [(summary, 99), (event, 0.1), (other, 0.0)]
    votes = source_support(route, 3)
    assert votes == {(a.scope, 1): 1 / 8, (a.scope, 2): 1 / 5, (other.scope, 2): 1 / 6}
    l1 = [(a, 1), (b, 0)]
    ranked = rank_hybrid(l1, l1, l2_vector=route, constant=3)
    scores = {d.key: score for d, score in ranked}
    assert scores[a.key] == 2 / 4 + 1 / 8
    assert scores[b.key] == 2 / 5 + 1 / 5
    assert source_support([(doc(9, 'no sources', 'summaries'), 1)], 3) == {}
    cross = rank_hybrid(l1, [], l2_vector=[(other, 1)])
    assert dict(cross)[b] == 1 / 12


def test_fixed_hybrid_promotes_source_and_keeps_direct_knowledge():
    a, b = doc(1), doc(2, 'second')
    l1 = [(a, 10), (b, 1)]
    knowledge = doc(3, 'derived', 'summaries', source_l1_ids=[2, 999])
    route = [(knowledge, 0.1)]
    new = rank_hybrid(l1, l1, l2_vector=route)
    assert [d for d, _ in new] == [b, a, knowledge]
    assert dict(new)[b] > dict(new)[a]
    assert dict(new)[knowledge] > 0
    limited = rank_hybrid(l1, l1, l2_vector=route, candidate_k=1)
    assert [d for d, _ in limited] == [a, knowledge]


def test_uncovered_lexical_lead_can_compete_without_forcing_a_slot():
    originals = [(doc(i, str(i)), 0) for i in range(1, 5)]
    fact = doc(6, kind='facts', subject='Ann', predicate='likes', object='tea', source_l1_ids=[99])
    for ids, expected in [([99], 2), ([], 2), ([1, 99], 2), ([1], 1)]:
        lead = replace(fact, source_ids=frozenset(ids))
        ranked = rank_hybrid(originals, originals, [(lead, 1)], top_k=2)
        assert dict(ranked)[lead] == expected / 11
        assert (lead in [d for d, _ in ranked[:2]]) == (expected == 2)
        selected, _ = select_results(ranked, 2, 4, True)
        assert [d.content for d, _ in selected] == ['1', '2']
    assert rank_hybrid([], [], [(fact, 1)])[0][0] == fact


def test_entity_frequency_changes_vote_strength_as_well_as_rank():
    from mems.domain.services.retrieval import entity_weights

    assert entity_weights('Ann and Mary', [('ann',)] * 4 + [('mary',), ('joe',), ()]) == [0.5] * 4 + [1, 0, 0]
    assert entity_weights('Joann and 张三', [('ann',), ('张三', '李四')]) == [0, 0.5]
    common = doc(1, kind='events', subject='Ann')
    specific = doc(2, 'rare', 'summaries')
    routes = ([], [], [], [(specific, 0.01), (common, 0.0)], [(common, 0.01)])
    assert rank_hybrid(*routes)[0][0] == specific


def test_protection_uses_second_fused_match_only_when_it_adds_evidence():
    originals = [(doc(i, str(i)), 1) for i in range(1, 4)]
    first = doc(1, 'covered', 'summaries', source_l1_ids=[1])
    second = doc(2, 'new', 'summaries', source_l1_ids=[2, 9])
    third = doc(3, 'other', 'summaries', source_l1_ids=[12])
    route = [(first, 1), (second, 1), (third, 1)]
    ranked = rank_hybrid(originals, originals, route, top_k=3)
    assert dict(ranked)[second] > dict(ranked)[third]
    assert second in dict(select_results(ranked, 3, 100, True)[0])
    ineligible = [
        replace(second, content='1'),
        replace(second, source_ids=frozenset([2])),
        replace(second, source_ids=frozenset()),
        replace(second, content='x' * 101),
    ]
    for candidate in ineligible:
        assert _supplement_key(
            originals, [(first, 1), (candidate, 1), (third, 1)], set(), 3, 100,
        ) is None


def test_protection_uses_actual_budget_and_only_one_vote():
    originals = [(doc(1, 'long'*20), 1), (doc(2, 'ok'), 1)]
    lead = doc(1, 'abc', 'summaries', source_l1_ids=[1])
    other = doc(2, 'xyz', 'summaries', source_l1_ids=[3])
    route = [(lead, 1), (other, 1)]
    ranked = rank_hybrid(originals, originals, route, top_k=1, max_chars=3)
    assert dict(ranked)[lead] >= 2/11
    assert dict(ranked)[other] == 1/12
    assert select_results(ranked, 1, 3, True)[0][0][0] == lead


def test_subject_mode_limits_conflict_to_explicit_scoped_direct_knowledge():
    alice = doc(1, kind='facts', subject_kind='named', subject=' Ａlice ', object='Bob', source_l1_ids=[2])
    bob = doc(2, kind='events', subject_kind='named', subject='Bob', action='ran', source_l1_ids=[1])
    other = replace(bob, scope=('other',), key='other')
    item = doc(1, 'Alice said Bob ran')
    route = [(bob,1), (alice,1), (other,1)]
    assert alice.named_subject == 'alice' and alice.entities == ('alice', 'bob')
    assert item.named_subject is None
    def scores(query):
        return dict(rank_hybrid([(item,1)], [], route, route, query=query, top_k=5))
    neutral = scores('unknown')
    assert scores('Alice') == {**neutral, bob: neutral[bob]*.5}
    assert scores('Bob') == {**neutral, alice: neutral[alice]*.5}
    for q in ['Alice and Bob', 'Malice', 'unknown', '']:
        if q != 'unknown':
            assert scores(q) == neutral
    for subject_kind in ['legacy_unknown', 'owner']:
        assert doc(kind='profiles', subject_kind=subject_kind, subject='Alice').named_subject is None
    assert doc(kind='summaries', subject_kind='named', subject='Alice').named_subject is None
    assert doc(kind='profiles', subject_kind='named', subject='User').named_subject is None


def test_subject_conflict_cannot_gain_supplement_and_uses_complete_names():
    lead = doc(1, kind='profiles', subject_kind='named', subject='李四', source_l1_ids=[4])
    next_doc = doc(2, kind='facts', subject_kind='named', subject='张三', source_l1_ids=[5])
    first = [(doc(1),1)]
    ranked = rank_hybrid(first, first, [(lead,1), (next_doc,1)], query='张三喜欢什么', top_k=1)
    assert dict(ranked)[lead] == 1/11
    assert dict(ranked)[next_doc] == 1/12 + 1/11
