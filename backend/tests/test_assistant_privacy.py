"""Privacy checks for model evidence and replayable voice registration."""

import json
import logging

import pytest

from app.agent import chat, voice
from app.agent.privacy import MASK, PII_PATTERN, mask_matches
from app.cli.seed import uid
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.models import IdempotencyKey
from conftest import signin


MAIN = uid('term/main')
STUDENT = uid('student/student01')
SECTION = uid('section/main/CS101/A')
PASSPHRASE = 'fixture marzipan comet'
SPOKEN = f'Please add CS101. My passphrase is {PASSPHRASE}.'
MASKED_SPOKEN = 'Please add CS101. My [redacted].'


@pytest.mark.parametrize(('utterance', 'language', 'expected'), [
    (f'Passphrase is {PASSPHRASE}; show CS101.', 'en', '[redacted]; show CS101.'),
    (f"My password’s {PASSPHRASE}! Show CS101.", 'en', 'My [redacted]! Show CS101.'),
    (f'Password {PASSPHRASE}\nShow CS101.', 'en', '[redacted]\nShow CS101.'),
    (f'Pass phrase:\n{PASSPHRASE}\nShow CS101.', 'en', '[redacted]\nShow CS101.'),
    (f'ＰＡＳＳＷＯＲＤ： {PASSPHRASE}。查 CS101。', 'zh', '[個資]。查 CS101。'),
    (f'我的密碼為「{PASSPHRASE}」。查 CS101。', 'zh', '我的[個資]。查 CS101。'),
    (f'通關密語：{PASSPHRASE}。查 CS101。', 'zh', '[個資]。查 CS101。'),
])
def test_passphrase_redaction_preserves_other_sentences(utterance, language, expected):
    assert mask_matches(utterance, PII_PATTERN, MASK[language]) == expected


def test_query_trace_uses_only_safe_controls_and_drops_raw_model_fields(client, monkeypatch, caplog):
    signin(client)
    monkeypatch.setattr(settings, 'chat_stub', False)
    monkeypatch.setattr(settings, 'llama_base_url', 'http://192.0.2.10:11434')
    keyword = 'fixture-query-label'

    async def request_plan(message, *, system_instruction, meta):
        assert PASSPHRASE not in message and '[redacted]' in message
        meta['output_tokens'] = 14
        return {'tool': 'courses', 'keyword': keyword, 'weekday': 2, 'topic': PASSPHRASE}

    monkeypatch.setattr(chat, 'request_plan', request_plan)
    with caplog.at_level(logging.INFO, logger='courses.agent'):
        response = client.post('/api/v1/chat', json={
            'message': f'List courses matching {keyword} on Tuesday. My password is {PASSPHRASE}.',
            'term_id': MAIN,
        })
    assert response.status_code == 200, response.text
    trace = response.json()['agent']['llm']
    assert trace == {'output_tokens': 14, 'output': {'tool': 'courses', 'weekday': 2}}
    event = next(json.loads(r.getMessage()) for r in caplog.records if '"graph": "course_assistant"' in r.getMessage())
    assert event['llm'] == {'output_tokens': 14}
    assert PASSPHRASE not in caplog.text + response.text and keyword not in caplog.text + response.text


def voice_request(client, request_key='voice-choice'):
    return client.post('/api/v1/chat/voice', data={'term_id': MAIN},
                       files={'audio': ('fixture.webm', b'fixture', 'audio/webm')},
                       headers={'Idempotency-Key': request_key})


def confirm(client, message, request_key):
    return client.post('/api/v1/chat', json={
        'term_id': MAIN, 'message': message, 'section_id': SECTION, 'choice_key': 'voice-choice',
    }, headers={'Idempotency-Key': request_key})


@pytest.mark.parametrize('legacy', [False, True])
def test_voice_offer_can_replay_and_confirm_without_exposing_secret(client, monkeypatch, legacy):
    async def recognize(*args):
        return SPOKEN

    monkeypatch.setattr(voice, 'recognize', recognize)
    signin(client)
    initial = voice_request(client)
    assert initial.status_code == 200, initial.text
    reply = initial.json()
    assert reply['transcript'] == MASKED_SPOKEN and reply['choice_key'] == 'voice-choice'

    with SessionLocal.begin() as db:
        row = db.get(IdempotencyKey, (STUDENT, MAIN, 'voice-choice'))
        stored = row.response_body
        assert stored['transcript'] == MASKED_SPOKEN and PASSPHRASE not in json.dumps(stored)
        assert '_choice_message_digest' in stored
        if legacy:
            # Old rows can still exist after an upgrade. Reading one should not return its raw transcript.
            body = {key: value for key, value in stored.items() if key != '_choice_message_digest'}
            body['transcript'] = SPOKEN
            body['agent']['llm']['output']['course'] = PASSPHRASE
            row.response_body = body

    async def unexpected(*args):
        pytest.fail('Voice replay must not need speech recognition again')

    monkeypatch.setattr(voice, 'recognize', unexpected)
    replay = voice_request(client)
    assert replay.status_code == 200 and replay.json() == reply
    assert PASSPHRASE not in replay.text and '_choice_message_digest' not in replay.text
    invalid = confirm(client, 'Please add CS201.', 'other-prompt')
    assert invalid.status_code == 409 and invalid.json()['code'] == 'CHAT_CHOICE_INVALID'
    accepted = confirm(client, MASKED_SPOKEN, 'confirm-voice')
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()['action']['section_id'] == SECTION
    assert confirm(client, MASKED_SPOKEN, 'confirm-voice').json() == accepted.json()


def test_voice_write_keeps_only_masked_transcript(client, monkeypatch):
    async def recognize(*args):
        return f'Please add CS101 section A. My password is {PASSPHRASE}.'

    monkeypatch.setattr(voice, 'recognize', recognize)
    signin(client)
    response = voice_request(client, 'direct-voice')
    assert response.status_code == 200, response.text
    assert response.json()['action']['status'] == 'ENROLLED'
    assert response.json()['transcript'] == 'Please add CS101 section A. My [redacted].'
    with SessionLocal() as db:
        row = db.get(IdempotencyKey, (STUDENT, MAIN, 'direct-voice'))
        assert row.response_body['transcript'] == response.json()['transcript']
        assert PASSPHRASE not in json.dumps(row.response_body)
    assert voice_request(client, 'direct-voice').json() == response.json()
