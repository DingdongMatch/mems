"""Explicit adapter for old synthetic test payloads; never used in production."""
from __future__ import annotations

import re

from mems.domain.services.extraction import decode_input


def wire_fixture(payload: dict, messages: list[dict[str, str]]) -> dict:
    primary = decode_input(messages)['primary']
    user = re.search(r'^user:[ \t]*(.*?)(?=^(?:user|assistant|system|developer|tool):|\Z)',
                     primary['text'], re.I | re.M | re.S)
    quote = user[1].rstrip('\n') if user else primary['text']
    ref = {'source_id': primary['source_id'], 'quote': quote}
    subject = {'kind': 'owner', 'name': None, 'evidence': [ref]}
    result = {'profile_updates': [], 'facts': [], 'events': [], 'summary_claims': []}
    for item in payload.get('profile_updates', []):
        result['profile_updates'].append({
            'subject': subject, 'category': item['category'] if item['category'] in {'like','dislike','habit','style','identity','value'} else 'habit',
            'key': item['key'], 'value': item['value'], 'confidence': item.get('confidence', .9),
            'evidence': [ref],
        })
    for item in payload.get('facts', []):
        result['facts'].append({
            'subject': subject, 'relation': {'主要使用':'primary_tool','喜欢':'likes'}.get(item['relation'],item['relation']),
            'object': item['object'], 'fact_type': item.get('fact_type','general'),
            'confidence': item.get('confidence',.9), 'evidence':[ref], 'modality':'asserted',
        })
    for item in payload.get('events', []):
        result['events'].append({'subject':subject, 'action':item['action'], 'object':item.get('object',''),
                                 'time':None, 'importance':item.get('importance',5), 'modality':'asserted','evidence':[ref]})
    if payload.get('long_term_summary'):
        result['summary_claims'] = [{'text': payload['long_term_summary'], 'evidence':[ref]}]
    return result
