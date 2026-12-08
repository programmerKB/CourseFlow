"""Exercise the diagnostic CLI without connecting to an actual model server."""

import json
import sys

import pytest

from app.cli import verify_llama


@pytest.fixture(autouse=True)
def available_model(monkeypatch):
    async def server_status():
        return {'ok': True, 'model_is_llama_3_2_3b': True}

    monkeypatch.setattr(verify_llama.llama, 'server_status', server_status)
    monkeypatch.setattr(verify_llama.settings, 'chat_stub', False)


@pytest.mark.parametrize('args, probe_count, exit_status', [
    ([], 6, 1),
    (['Please enroll me in CS101, section A.'], 1, 0),
    (['--server-only'], 0, 0),
])
def test_only_built_in_probes_require_expected_decisions(monkeypatch, capsys, args, probe_count, exit_status):
    calls = []

    async def unsupported(system, message, schema, *, meta):
        calls.append(message)
        return {'intent': 'unsupported'}

    monkeypatch.setattr(verify_llama.llama, 'chat_json', unsupported)
    monkeypatch.setattr(sys, 'argv', ['verify_llama', *args])
    with pytest.raises(SystemExit) as result:
        verify_llama.main()
    assert result.value.code == exit_status
    assert len(calls) == probe_count

    output = capsys.readouterr()
    rows = json.loads(output.out).get('results', [])
    assert len(rows) == probe_count
    if not args:
        assert all(row['error'] == 'LLAMA_PROBE_MISMATCH' and row['mismatched_fields'] for row in rows)
        assert 'LLAMA_PROBE_MISMATCH' in output.err
    else:
        assert all('error' not in row for row in rows)


def test_built_in_probes_use_registration_guards(monkeypatch, capsys):
    async def model(system, message, schema, *, meta):
        # The eligibility question and negative instruction are protected even when model flags
        # are missing, as are explicit commands whose course and section appear in the sentence.
        intent = 'drop_course' if 'drop' in message or 'Remove' in message else 'add_course'
        return {'intent': intent}

    monkeypatch.setattr(verify_llama.llama, 'chat_json', model)
    monkeypatch.setattr(sys, 'argv', ['verify_llama'])
    with pytest.raises(SystemExit) as result:
        verify_llama.main()
    assert result.value.code == 0

    rows = json.loads(capsys.readouterr().out)['results']
    decisions = [row['decision'] for row in rows]
    assert [(row['route'], row['intent'], row['course'], row['section']) for row in decisions[:4]] == [
        ('write', 'add_course', 'CS101', 'A'),
        ('write', 'add_course', 'CS101', 'A'),
        ('write', 'drop_course', 'CS101', 'A'),
        ('write', 'drop_course', 'CS101', 'A'),
    ]
    assert [(row['route'], row['reply']) for row in decisions[4:]] == [('read', 'eligibility'), ('read', 'no_change')]
