"""Active extraction instructions are English; data retains its source language."""
from mems.domain.services.extraction import ExtractionV2, pipeline_fingerprint
from mems.domain.services.prompts import EXTRACTION_SYSTEM_PROMPT, EXTRACTION_USER_PROMPT


def test_extraction_contract_and_no_llm_reconciliation():
    assert '__INPUT__' in EXTRACTION_USER_PROMPT
    assert '__SCHEMA__' in EXTRACTION_USER_PROMPT
    assert 'Reconciliation belongs to deterministic server code' in EXTRACTION_SYSTEM_PROMPT
    assert set(ExtractionV2.model_fields) == {'discarded', 'profile_updates', 'facts', 'events', 'summary_claims'}


def test_english_instructions_preserve_language_and_evidence():
    assert not any('\u4e00' <= c <= '\u9fff' for c in EXTRACTION_SYSTEM_PROMPT + EXTRACTION_USER_PROMPT)
    for phrase in ('contiguous verbatim', 'language of their supporting source', 'name=null', 'time=null', 'empty arrays'):
        assert phrase in EXTRACTION_SYSTEM_PROMPT
    fingerprint = pipeline_fingerprint()
    assert fingerprint.startswith('v2:')
    assert len(fingerprint) == 67
