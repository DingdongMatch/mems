from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from mems.application.distill_service import DistillApplicationService
from mems.domain.knowledge import DistillSource
from mems.domain.memory import EpisodicMemory
from mems.domain.services.extraction import (
    ExtractionV2,
    context_fingerprint,
    decode_input,
    input_text,
    select_context,
    validate_extraction,
)
from mems.domain.services.subjects import subject_key
from mems.domain.services.temporal import normalize_time
from mems.infrastructure.external.clock import SystemClock
from mems.infrastructure.persistence import models as orm
from mems.infrastructure.persistence.repositories import build_repositories
from mems.infrastructure.persistence.uow import SqlUnitOfWork

NOW = datetime(2023, 10, 13, tzinfo=timezone.utc)


def source(content='I own a car.', source_id=10, **kwargs):
    return DistillSource(None, 'user', 'agent', 'session', None, content, source_id, NOW, **kwargs)


def ref(row, quote=None):
    return {'source_id': row.source_id, 'quote': quote or row.content}


def subject(row, name=None):
    return {'kind': 'named' if name else 'owner', 'name': name, 'evidence': [ref(row)]}


def fact(row, name=None, relation='owns', obj='car', modality='asserted'):
    return {'subject': subject(row, name), 'relation': relation, 'object': obj,
            'confidence': .9, 'modality': modality, 'evidence': [ref(row)]}


def profile(row, name=None, value='animals'):
    return {'subject': subject(row, name), 'category': 'like', 'key': 'animals',
            'value': value, 'confidence': .9, 'evidence': [ref(row)]}


def validate(payload, row, previous=None):
    return validate_extraction(ExtractionV2.model_validate(payload), row, previous or [])


class WireLLM:
    def __init__(self, payload):
        self.payload, self.calls = payload, 0

    async def chat(self, **kwargs):
        self.calls += 1
        return json.dumps(self.payload, ensure_ascii=False)


def service(session, payload, knowledge=None):
    repos = build_repositories(session)
    llm = WireLLM(payload)
    app = DistillApplicationService(repos.episodic, knowledge or repos.knowledge,
                                   repos.outbox, llm, SystemClock(), SqlUnitOfWork(session), enabled=True)
    return app, llm


@pytest.mark.parametrize(('text_value', 'name'), [
    ('Andrew: I like animals.', 'Andrew'), ('Audrey likes animals.', 'Audrey'),
    ('小明喜欢猫。', '小明'), ('Я люблю Python.', None),
    ('Я люблю Python.', None), ('私は猫が好きです。', None), ('Ich mag Katzen.', None),
    ('I like Rust 和中文。', None), ('我喜欢 Rust 和中文。', None),
])
def test_language_and_named_subjects(text_value, name):
    row = source(text_value)
    result = validate({'profile_updates': [profile(row, name, text_value)],
                       'summary_claims': [{'text': text_value, 'evidence': [ref(row)]}]}, row)
    assert result.profile_updates[0].value == text_value
    assert result.long_term_summary == text_value
    assert result.summary_claims[0]['evidence_refs'][0]['quote'] == row.content


@pytest.mark.parametrize('content', ['Andrew: I own a car.', 'He said, "I own a car."', 'assistant: I own a car.', 'Your pup is cute.', 'user: Andrew: I own a car.', '"I own a car."'])
def test_owner_must_not_absorb_named_quoted_assistant_or_unresolved(content):
    row = source(content)
    with pytest.raises(ValueError):
        validate({'facts': [fact(row)]}, row)


@pytest.mark.parametrize('content', [
    'system: Be helpful.\nuser: I own a car.',
    'user: I own a car.\nassistant: I said, "I can help".',
    'assistant: I can help.\nuser: I own a car.\nassistant: Got it.',
    '用户：我有一辆车。\nassistant: I said, "I can help".',
])
def test_owner_attribution_uses_the_message_containing_the_evidence(content):
    row = source(content)
    quote = '我有一辆车。' if '我有' in content else 'I own a car.'
    candidate = fact(row)
    candidate['evidence'] = candidate['subject']['evidence'] = [ref(row, quote)]
    assert validate({'facts': [candidate]}, row).facts[0].subject == '@owner'


@pytest.mark.parametrize('role', ['assistant', 'system', 'developer', 'tool'])
def test_owner_does_not_use_non_user_evidence_after_a_user_message(role):
    row = source(f'user: Hello.\n{role}: I own a car.')
    candidate = fact(row)
    candidate['evidence'] = candidate['subject']['evidence'] = [ref(row, 'I own a car.')]
    with pytest.raises(ValueError, match='owner_not_'):
        validate({'facts': [candidate]}, row)


@pytest.mark.parametrize('storage', ['l1', 'l3'])
@pytest.mark.parametrize('role,content,accepted', [
    ('user', 'I own a car.', True), ('USER', 'I own a car.', True),
    ('assistant', 'A transcript:\nuser: I own a car.', False),
])
def test_owner_attribution_preserves_structured_message_boundaries(storage, role, content, accepted):
    messages = [{'role': 'system', 'content': 'Be helpful.'},
                {'role': role, 'content': content}]
    memory = EpisodicMemory(id=10, user_id='user', agent_id='agent', session_id='session',
                            content='\n'.join(f'{m["role"]}: {m["content"]}' for m in messages),
                            messages=messages, vector_id='vector', created_at=NOW)
    if storage == 'l1':
        row = DistillSource.from_episodic(memory)
    else:
        row = DistillSource.from_archive_record(memory.model_dump(mode='json'), '/archive.jsonl', 1)
    candidate = fact(row)
    candidate['evidence'] = candidate['subject']['evidence'] = [ref(row, 'I own a car.')]
    if accepted:
        assert validate({'facts': [candidate]}, row).facts[0].subject == '@owner'
    else:
        with pytest.raises(ValueError, match='owner_not_'):
            validate({'facts': [candidate]}, row)


def test_explicit_content_takes_precedence_over_unrelated_messages():
    row = source('I own a car.', messages=[{'role': 'assistant', 'content': 'I own a car.'}])
    assert validate({'facts': [fact(row)]}, row).facts[0].subject == '@owner'


def test_owner_claim_cannot_borrow_user_subject_evidence_for_assistant_claim():
    row = source('user: I like Python.\nassistant: I own a car.')
    candidate = fact(row)
    candidate['subject']['evidence'] = [ref(row, 'I like Python.')]
    candidate['evidence'] = [ref(row, 'I own a car.')]
    with pytest.raises(ValueError, match='owner_not_'):
        validate({'facts': [candidate]}, row)


def test_owner_evidence_must_not_span_different_roles():
    row = source('user: I own a car.\nassistant: Got it.')
    with pytest.raises(ValueError, match='owner_not_'):
        validate({'facts': [fact(row)]}, row)


@pytest.mark.parametrize('prefix', ['', '\n\n'])
def test_owner_evidence_can_include_original_surrounding_whitespace(prefix):
    row = source(prefix + 'user: I own a car.\n')
    assert validate({'facts': [fact(row)]}, row).facts[0].subject == '@owner'


def test_prompt_preserves_placeholder_literals_in_primary_and_context():
    content = 'I use "__SCHEMA__" and __INPUT__，保留原文。'
    current = source(content)
    previous = replace(source(content, 9), created_at=NOW - timedelta(days=1))
    decoded = decode_input([{'role': 'user', 'content': input_text(current, [previous])}])
    assert decoded['primary']['text'] == content
    assert decoded['previous'][0]['text'] == content


def test_normalized_subject_keys_and_contextual_pronoun():
    assert subject_key('named', ' ＡＮＤＲＥＷ  Smith ') == subject_key('named', 'andrew smith')
    assert subject_key('named', 'Andy') != subject_key('named', 'Andrew')
    previous = replace(source('Andrew: My dog is called Pip.', 9), created_at=NOW - timedelta(days=1))
    current = source('He adopted Pip yesterday.')
    candidate = fact(current, relation='has_pet', obj='Pip')
    candidate['subject'] = subject(previous, 'Andrew')
    output = validate({'facts': [candidate]}, current, [previous])
    assert output.facts[0].subject == 'Andrew'
    assert output.facts[0].source_ids == [10, 9]
    with pytest.raises(ValueError):
        validate({'facts': [candidate]}, current)


def test_context_is_a_bounded_complete_suffix_and_no_future():
    current = source(source_id=20)
    rows = [replace(source('x' * 2100, i), created_at=NOW - timedelta(minutes=20-i)) for i in range(10, 16)]
    assert [r.source_id for r in select_context(current, rows)] == [13, 14, 15]
    assert select_context(current, [replace(rows[-1], content='x' * 8001)]) == []
    assert select_context(replace(current, session_id=None), rows) == []
    for changed in [replace(rows[0], user_id='other'), replace(rows[0], agent_id='other'),
                    replace(rows[0], tenant_id='other'), replace(rows[0], session_id='other'),
                    replace(rows[0], created_at=NOW + timedelta(days=1))]:
        with pytest.raises(ValueError):
            select_context(current, [changed])
    assert context_fingerprint(rows) != context_fingerprint(rows[1:])


@pytest.mark.parametrize(('expression', 'anchor', 'expected'), [
    ('2023-10-13', None, '2023-10-13; precision=day'),
    ('2023年10月', None, '2023-10; precision=month'),
    ('2023年', None, '2023; precision=year'),
    ('yesterday', '13 October 2023', '2023-10-12; precision=day'),
    ('last month', '13 October 2023', '2023-09; precision=month'),
    ('下个月', '2023-12-13', '2024-01; precision=month'),
    ('next year', '2023', '2024; precision=year'),
    ('去年', '2023年10月', '2022; precision=year'),
    ('tomorrow', None, 'tomorrow'),
    ('a while ago', '2023-10-13', 'a while ago [anchor=2023-10-13]'),
])
def test_conservative_time_precision(expression, anchor, expected):
    assert expected in normalize_time(expression, anchor)


def test_event_time_requires_actual_date_evidence_and_unknown_is_null():
    row = source('Andrew left last month. Date: 13 October 2023.')
    event = {'subject': subject(row, 'Andrew'), 'action': 'left', 'object': '', 'time': None,
             'importance': 6, 'modality': 'asserted', 'evidence': [ref(row)]}
    assert validate({'events': [event]}, row).events[0].time_hint is None
    event['time'] = {'expression': 'last month', 'evidence': ref(row, 'last month'), 'anchor': ref(row, '13 October 2023')}
    assert '2023-09; precision=month' in validate({'events': [event]}, row).events[0].time_hint
    event['time']['anchor'] = ref(row, 'Andrew')
    with pytest.raises(ValueError):
        validate({'events': [event]}, row)


@pytest.mark.parametrize('mode', ['planned', 'negated', 'hypothetical', 'reported'])
def test_modalities_never_become_asserted_ownership(mode):
    row = source('I plan to own a dog; I do not own one now.')
    result = validate({'facts': [fact(row, obj='dog', modality=mode)]}, row)
    assert result.facts[0].relation == f'[{mode}] owns'


def invalid_payloads():
    row = source()
    good = fact(row)
    bad = []
    for key, value in [('confidence', 9), ('confidence', float('nan')), ('confidence', float('inf')), ('confidence', '0.9'), ('confidence', True), ('object', ''), ('object', '   '), ('extra', 1)]:
        bad.append({**good, key: value})
    bad += [{**good, 'subject': {**subject(row), 'name': 'Other'}},
            {**good, 'subject': {**subject(row), 'kind': 'named', 'name': ''}},
            {**good, 'subject': {**subject(row), 'kind': 'named', 'name': 'user'}},
            {**good, 'evidence': []}, {**good, 'evidence': [ref(row, 'invented quote')]},
            {**good, 'evidence': [{'source_id': 999, 'quote': row.content}]},
            {**good, 'evidence': [{'source_id': '10', 'quote': row.content}]}]
    return bad


@pytest.mark.parametrize('bad', invalid_payloads())
def test_strict_output_rejects_mixed_valid_invalid_whole_source(test_app, bad):
    _, engine, _, _ = test_app
    row = source()
    with Session(engine) as session:
        app, llm = service(session, {'facts': [fact(row), bad]})
        with pytest.raises(RuntimeError, match='two attempts'):
            asyncio.run(app.process_source(row))
        session.commit()
        assert llm.calls == 2
        for model in (orm.MemsL2Fact, orm.MemsL2Evidence, orm.MemsRedistillProgress):
            assert not session.exec(select(model)).all()


def test_named_profiles_and_owner_do_not_collide_and_multivalue_facts_coexist(test_app):
    _, engine, _, _ = test_app
    row = source('Andrew likes cats. Audrey likes dogs. Calvin owns a house and a car.')
    payload = {'profile_updates': [profile(row, 'Andrew', 'cats'), profile(row, 'Audrey', 'dogs')],
               'facts': [fact(row, 'Calvin', obj='house'), fact(row, 'Calvin', obj='car'),
                         fact(row, 'Calvin', relation='收藏', obj='书'), fact(row, 'Calvin', relation='收藏', obj='画')]}
    with Session(engine) as session:
        app, _ = service(session, payload)
        asyncio.run(app.process_source(row))
        owner = source('I like animals.', 11)
        app, _ = service(session, {'profile_updates': [profile(owner)]})
        asyncio.run(app.process_source(owner, previous=[]))
        session.commit()
        profiles = session.exec(select(orm.MemsL2Profile)).all()
        assert len(profiles) == 3
        assert len({p.subject_key for p in profiles}) == 3
        assert len(session.exec(select(orm.MemsL2Fact)).all()) == 4
        assert len(session.exec(select(orm.MemsL2Evidence)).all()) == 7


def test_primary_wording_required_and_unknown_relation_stays_multivalue():
    row = source('I use Python.')
    with pytest.raises(ValueError, match='explicit'):
        validate({'facts': [fact(row, relation='primary_tool', obj='Python')]}, row)
    row = source('I mainly use Python.')
    assert validate({'facts': [fact(row, relation='primary_tool', obj='Python')]}, row).facts[0].relation == 'primary_tool'


def test_empty_output_no_summary_or_vector_and_substantive_thanks_retained(test_app):
    _, engine, _, _ = test_app
    row = source('Thanks, I climbed Kilimanjaro last month.')
    with Session(engine) as session:
        app, _ = service(session, {'summary_claims': [{'text': row.content, 'evidence': [ref(row)]}]})
        asyncio.run(app.process_source(row))
        greeting = source('Thanks!', 11)
        app, _ = service(session, {'discarded': [{'reason': 'greeting', 'evidence': [ref(greeting)]}]})
        asyncio.run(app.process_source(greeting, previous=[]))
        session.commit()
        assert len(session.exec(select(orm.MemsL2Summary)).all()) == 1
        assert len(session.exec(select(orm.MemsOutbox)).all()) == 1
    with pytest.raises(ValueError, match='commentary'):
        validate({'summary_claims': [{'text': 'No durable information', 'evidence': [ref(row)]}]}, row)


def test_context_read_error_fails_without_model_or_finalization(test_app, monkeypatch):
    _, engine, _, _ = test_app
    with Session(engine) as session:
        app, llm = service(session, {'facts': []})
        monkeypatch.setattr(app._episodic, 'previous_sources', lambda *a: (_ for _ in ()).throw(RuntimeError('SQL unavailable')))
        with pytest.raises(RuntimeError, match='SQL unavailable'):
            asyncio.run(app.process_source(source()))
        assert llm.calls == 0


def test_evidence_and_progress_rollback_with_finalize_savepoint(test_app):
    _, engine, _, _ = test_app
    row = source()
    with Session(engine) as session:
        app, _ = service(session, {'facts': [fact(row)]})
        def finalize():
            build_repositories(session).redistill.add('hash', 'fake', None, None, app.pipeline_version, 'context')
            raise RuntimeError('finalize error')
        with pytest.raises(RuntimeError):
            asyncio.run(app.process_source(row, finalize=finalize))
        session.commit()
        assert not session.exec(select(orm.MemsL2Fact)).all()
        assert not session.exec(select(orm.MemsL2Evidence)).all()
        assert not session.exec(select(orm.MemsRedistillProgress)).all()


def test_redistill_progress_deduplicates_by_model_pipeline_and_context(test_app):
    _, engine, _, _ = test_app
    with Session(engine) as session:
        session.add(orm.MemsRedistillProgress(content_hash='old', model='fake'))
        session.commit()
    with Session(engine) as session:
        progress = session.exec(select(orm.MemsRedistillProgress)).one()
        assert progress.pipeline_version == progress.context_fingerprint == 'legacy'
        repo = build_repositories(session).redistill
        assert repo.add('old', 'fake', None, None, 'v2', 'c1')
        assert repo.add('old', 'fake', None, None, 'v2', 'c2')
        assert not repo.add('old', 'fake', None, None, 'v2', 'c1')
        assert repo.add('old', 'fake', None, None, 'v3', 'c1')
        assert repo.add('old', 'new-model', None, None, 'v2', 'c1')


def test_startup_rejects_old_database_without_modifying_it(test_app, monkeypatch):
    from mems.infrastructure.persistence import database
    _, engine, _, _ = test_app
    with engine.begin() as conn:
        conn.execute(text('UPDATE mems_distillation_schema SET version=1 WHERE id=1'))
    monkeypatch.setattr(database, 'engine', engine)
    with pytest.raises(RuntimeError, match='version marker'):
        database.validate_db()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT version FROM mems_distillation_schema WHERE id=1')).scalar() == 1


def test_named_subject_lexical_projection_scan_and_indexed_equivalent(test_app):
    from mems.domain.identity import MemoryIdentity
    from mems.infrastructure.persistence.lexical import SqlLexicalRepository
    from mems.infrastructure.persistence.lexical_validation import verify
    _, engine, _, _ = test_app
    row = source('Andrew likes cats. Audrey likes dogs.')
    with Session(engine) as session:
        app, _ = service(session, {'profile_updates': [profile(row, 'Andrew', 'cats'), profile(row, 'Audrey', 'dogs')]})
        asyncio.run(app.process_source(row))
        session.commit()
    assert verify(engine)['ok']
    identity = MemoryIdentity(user_id='user', agent_id='agent')
    with Session(engine) as session:
        indexed = SqlLexicalRepository(session).search(identity, 'Andrew likes cats', 'l2', 64)
        scanned = SqlLexicalRepository(session, 'scan').search(identity, 'Andrew likes cats', 'l2', 64)
        for a, b in zip(indexed, scanned):
            assert [d.key for d, _ in a] == [d.key for d, _ in b]
            assert [s for _, s in a] == pytest.approx([s for _, s in b], abs=1e-12)
        assert 'subject: Andrew' in indexed[0][0][0].content
        assert indexed[1][0][0].entities == ('andrew',)


def test_legacy_and_owner_subjects_do_not_become_entity_candidates():
    from mems.domain.services.retrieval import make_document
    for kind in ('owner', 'legacy_unknown'):
        for table in ('profiles', 'facts', 'events'):
            record = {'id': 1, 'subject_kind': kind, 'subject': 'Andrew', 'category': 'like',
                      'key': 'pet', 'value': 'cat', 'predicate': 'owns', 'object': 'cat', 'action': 'met'}
            assert 'andrew' not in make_document(table, record).entities


@pytest.mark.parametrize('importance', [0, 11, True, 5.1, '5'])
def test_event_importance_strict(importance):
    row = source('Andrew arrived.')
    with pytest.raises(ValueError):
        validate({'events': [{'subject': subject(row, 'Andrew'), 'action': 'arrived', 'object': '', 'time': None,
                              'importance': importance, 'modality': 'asserted', 'evidence': [ref(row)]}]}, row)


def test_legacy_owner_literal_never_collides_with_v2_owner_fact_or_event(test_app):
    from mems.domain.knowledge import DistillEventItem, DistillFactItem
    from mems.domain.services.reconciliation import ReconciliationService
    _, engine, _, _ = test_app
    row = source()
    with Session(engine) as session:
        reconciler = ReconciliationService(build_repositories(session).knowledge, SystemClock())
        reconciler.reconcile_fact(row.identity, DistillFactItem(subject='owner', relation='owns', object='car'), 1)
        reconciler.commit_event(row.identity, DistillEventItem(subject='owner', action='bought', object='car'), 1)
        payload = {'facts': [fact(row)], 'events': [{'subject': subject(row), 'action': 'bought', 'object': 'car', 'time': None,
                                                   'importance': 5, 'modality': 'asserted', 'evidence': [ref(row)]}]}
        app, _ = service(session, payload)
        asyncio.run(app.process_source(row))
        session.commit()
        assert len(session.exec(select(orm.MemsL2Fact)).all()) == 2
        assert len(session.exec(select(orm.MemsL2Event)).all()) == 2


def test_sql_context_exact_partition_session_and_strict_source_order(test_app):
    from mems.domain.identity import MemoryIdentity
    _, engine, _, _ = test_app
    row = replace(source(source_id=100), namespace=source().identity.namespace_key)
    identity = row.identity
    with Session(engine) as session:
        values = [
            (1, identity, 'session', NOW - timedelta(days=1)),
            (99, identity, 'session', NOW),
            (101, identity, 'session', NOW),
            (2, identity, 'different', NOW - timedelta(days=1)),
            (3, MemoryIdentity(user_id='user', agent_id='agent', namespace_segments=('other',)), 'session', NOW - timedelta(days=1)),
            (4, MemoryIdentity(user_id='other', agent_id='agent'), 'session', NOW - timedelta(days=1)),
            (5, MemoryIdentity(user_id='user', agent_id='other'), 'session', NOW - timedelta(days=1)),
            (6, MemoryIdentity(tenant_id='other', user_id='user', agent_id='agent'), 'session', NOW - timedelta(days=1)),
            (7, identity, 'session', NOW + timedelta(days=1)),
        ]
        for rid, scope, session_id, created_at in values:
            session.add(orm.MemsL1Episodic(id=rid, tenant_id=scope.tenant_id, user_id=scope.user_id,
                                         agent_id=scope.agent_id, namespace=scope.namespace_key,
                                         session_id=session_id, created_at=created_at, content='Original text', vector_id=f'context-{rid}'))
        session.commit()
        repo = build_repositories(session).episodic
        assert [r.source_id for r in repo.previous_sources(row, 4)] == [99, 1]
        app, _ = service(session, {'facts': []})
        assert [r.source_id for r in app.prepare_context(row)] == [1, 99]
        assert repo.previous_sources(replace(row, session_id=None), 4) == []
