"""BFCL-style evaluation: decoding, AST matching (Appendix H), dataset integrity, agent checks and report."""
# 【測試內容】BFCL 評估工具本身：解析、AST 比對、題目一致性與評分（app/cli/bfcl/）。

import json

import pytest

from app.cli.bfcl import checker, dataset, report
from app.cli.bfcl.functions import FUNCTIONS, intent_call, plan_call
from app.cli.bfcl.runner import compare_results, meets, score_prompt


def docs(*names):
    return {name: FUNCTIONS[name] for name in names}


def test_decode_follows_bfcl_ast_parsing():
    assert checker.decode('[add_course(course="CS101", section="A")]') == [{'add_course': {'course': 'CS101', 'section': 'A'}}]
    assert checker.decode('get_my_timetable()') == [{'get_my_timetable': {}}]
    assert checker.decode('```python\n[search_courses(weekday=2), search_courses(weekday=5)]\n```') == [
        {'search_courses': {'weekday': 2}}, {'search_courses': {'weekday': 5}}]
    # A bare JSON-style name stays a string (BFCL resolve_ast_by_type) and later fails the type check.
    assert checker.decode('[search_courses(has_seats=true)]') == [{'search_courses': {'has_seats': 'true'}}]
    for text in ('I cannot help with that.', '', '[add_course("CS101")]', '[1, 2]'):
        with pytest.raises(checker.DecodeError):
            checker.decode(text)


def test_ast_matching_rules():
    truth = dataset.complete({'add_course': {'course': ['CS101', '程式設計', 'Intro to Programming'], 'section': ['A']}})
    check = lambda call: checker.check_call(call, FUNCTIONS['add_course'], truth)[:2]  # noqa: E731
    assert check({'add_course': {'course': 'intro to programming', 'section': 'a'}}) == (True, None)  # case, spaces
    assert check({'add_course': {'course': 'CS-101', 'section': 'A'}}) == (True, None)  # punctuation stripped
    assert check({'drop_course': {'course': 'CS101'}}) == (False, 'function_mismatch')
    assert check({'add_course': {'section': 'A'}}) == (False, 'missing_required')
    assert check({'add_course': {'course': 'CS101', 'section': 'A', 'term': '115-1'}}) == (False, 'parameter_hallucination')
    assert check({'add_course': {'course': 101, 'section': 'A'}}) == (False, 'type_mismatch')
    assert check({'add_course': {'course': 'CS201', 'section': 'A'}}) == (False, 'value_mismatch')
    assert check({'add_course': {'course': 'CS101'}}) == (False, 'missing_required')  # the stated section is required
    # An unrequested optional parameter may be omitted or given as "" (BFCL possible answer "").
    loose = dataset.complete({'add_course': {'course': ['EE201']}})
    assert checker.check_call({'add_course': {'course': 'EE201', 'section': ''}}, FUNCTIONS['add_course'], loose)[0]
    assert checker.check_call({'add_course': {'course': 'EE201', 'section': 'A'}}, FUNCTIONS['add_course'],
                              loose)[1] == 'value_mismatch'
    search = dataset.complete({'search_courses': {'weekday': [2]}})
    assert search['search_courses']['has_seats'] == [False, '']
    assert checker.check_call({'search_courses': {'weekday': 2, 'has_seats': False}}, FUNCTIONS['search_courses'], search)[0]
    assert checker.check_call({'search_courses': {'weekday': 2, 'has_seats': 'true'}}, FUNCTIONS['search_courses'],
                              search)[1] == 'type_mismatch'
    assert checker.type_ok(5, 'float') and not checker.type_ok(5.0, 'integer') and not checker.type_ok(True, 'integer')


def test_parallel_matching_is_order_agnostic_and_all_or_nothing():
    truth = [dataset.complete({'search_courses': {'weekday': [day]}}) for day in (2, 5)]
    functions = docs('search_courses')
    assert checker.evaluate('parallel', [{'search_courses': {'weekday': 5}}, {'search_courses': {'weekday': 2}}],
                            functions, truth)[0]
    assert checker.evaluate('parallel', [{'search_courses': {'weekday': 2}}], functions, truth)[1] == 'wrong_count'
    assert checker.evaluate('parallel', [{'search_courses': {'weekday': 2}}, {'search_courses': {'weekday': 2}}],
                            functions, truth)[1] == 'value_mismatch'
    assert checker.evaluate('simple', None, functions, truth[:1])[1] == 'decode_error'
    # Hallucination measure: irrelevance passes without a call, relevance needs any call.
    assert checker.evaluate('irrelevance', None, functions, []) == (True, None, None)
    assert checker.evaluate('irrelevance', [{'search_courses': {}}], functions, [])[1] == 'irrelevance_call'
    assert checker.evaluate('relevance', [{'get_my_timetable': {}}], functions, [])[0]
    assert checker.evaluate('relevance', [], functions, [])[1] == 'relevance_no_call'


def test_dataset_is_deterministic_complete_and_consistent(tmp_path):
    counts = dataset.write(tmp_path / 'a')
    dataset.write(tmp_path / 'b')
    assert sum(counts.values()) == 1260
    assert counts == {f'{group}/{category}': size for group, sizes in dataset.SIZES.items()
                      for category, size in sizes.items()}
    for folder in ('data', 'possible_answer'):
        for path in (tmp_path / 'a' / folder).glob('*.jsonl'):
            assert path.read_text(encoding='utf-8') == (tmp_path / 'b' / folder / path.name).read_text(encoding='utf-8')
    data = dataset.load(tmp_path / 'a')
    ids = [entry['id'] for rows in data.values() for entry in rows]
    assert len(ids) == len(set(ids))
    sections = {(code, section) for code, (_, _, items) in dataset.CATALOG.items() for section in items}
    for (group, category), rows in data.items():
        for entry in rows:
            offered = {doc['name'] for doc in entry['function']}
            if group in ('single_turn', 'live'):
                assert entry['function'], entry['id']
                if category == 'irrelevance':
                    assert entry['ground_truth'] == []
                else:
                    for call in entry['ground_truth']:
                        name, args = next(iter(call.items()))
                        assert name in offered and set(args) == set(FUNCTIONS[name]['parameters']['properties'])
            flow = entry['courseflow']
            if flow:
                assert flow['route'] in ('english', 'chinese') and flow['actor'] in ('student01', 'student05')
                for turn in flow['turns']:
                    assert len(turn['message']) <= 1000 and turn['expect']['kind']
                    if turn['select']:
                        assert tuple(turn['select']) in sections
                    if turn['expect'].get('target'):
                        assert tuple(turn['expect']['target']) in sections
    assert data[('single_turn', 'simple')][0]['function'] and len(data[('single_turn', 'simple')][0]['function']) == 1
    assert all(len(entry['function']) > 1 for entry in data[('single_turn', 'multiple')])
    assert all(len(entry['ground_truth']) > 1 for entry in data[('single_turn', 'parallel')])
    assert {entry['augmentation'] for entry in data[('single_turn', 'irrelevance')]} >= {
        'unrelated', 'function_removal', 'parameter_removal', 'negation', 'third_party'}


def test_structured_outputs_map_to_function_calls():
    base = {'intent': 'add_course', 'course': 'CS101', 'section': 'A', 'weekday': None, 'has_seats': False,
            'negated': False, 'other_person': False, 'explicit_request': True}
    assert intent_call(base) == {'add_course': {'course': 'CS101', 'section': 'A'}}
    for change in ({'negated': True}, {'other_person': True}, {'explicit_request': False}, {'intent': 'greeting'}):
        assert intent_call({**base, **change}) is None
    assert intent_call({**base, 'intent': 'search_courses', 'course': None, 'weekday': 5, 'has_seats': True}) == {
        'search_courses': {'weekday': 5, 'has_seats': True}}
    plan = {'tool': 'courses', 'keyword': None, 'department': '電子系', 'weekday': 2, 'has_seats': True,
            'target_count': 3}
    assert plan_call(plan) == {'search_courses': {'department': '電子系', 'weekday': 2, 'has_seats': True}}
    assert plan_call({**plan, 'tool': 'recommend', 'topic': '晶片設計', 'target_count': 2}) == {
        'recommend_courses': {'topic': '晶片設計', 'count': 2}}
    assert plan_call({**plan, 'tool': 'greeting'}) is None


def obs(**values):
    return {'status': 200, 'mode': None, 'code': None, 'reason_code': None, 'intent': None, 'tools': [],
            'action': None, 'choices': [], 'sources': [], 'state': [], **values}


def test_agent_turn_checks():
    before = [['CS201', 'A']]
    add = {'kind': 'write', 'op': 'add', 'target': ['CS303', 'A']}
    assert meets(add, obs(tools=['add_course'], state=[['CS201', 'A'], ['CS303', 'A']]), before, 'english') == (True, None)
    assert meets(add, obs(status=409, code='TIME_CONFLICT', tools=['add_course'], state=before), before, 'english')[0]
    assert meets(add, obs(tools=['get_my_timetable'], state=before), before, 'english')[1] == 'empty_turn_response'
    assert meets(add, obs(tools=['add_course'], state=[['CS201', 'A'], ['CS302', 'A']]), before,
                 'english')[1] == 'instance_state_mismatch'
    clarify = {'kind': 'clarify', 'choices': [['CS101', 'A'], ['CS101', 'B']]}
    assert meets(clarify, obs(choices=[['CS101', 'A'], ['CS101', 'B']], state=before), before, 'english')[0]
    assert not meets(clarify, obs(choices=[['CS101', 'A']], state=before), before, 'english')[0]
    assert meets({'kind': 'no_write'}, obs(tools=['add_course'], status=409, state=before), before,
                 'english')[1] == 'execution_response_mismatch'
    assert meets({'kind': 'read', 'tool': 'courses'}, obs(intent='courses', state=before), before, 'chinese')[0]
    assert meets({'kind': 'tool'}, obs(tools=['drop_course'], state=[]), before, 'english')[0]
    assert meets({'kind': 'read', 'tool': 'get_my_timetable'}, obs(status=503, reason_code='LLAMA_TIMEOUT'), before,
                 'english')[1] == 'force_terminated'
    # Execution-response matching against the oracle's execution.
    entry = {'courseflow': {'turns': [{'expect': {'kind': 'read', 'result_set': True}},
                                      {'expect': add}]}}
    real = [obs(sources=['a'], valid=True, error_type=None), obs(status=409, code='SECTION_FULL', state=before,
                                                                  valid=True, error_type=None)]
    oracle = [obs(sources=['a', 'b'], valid=True), obs(status=409, code='TIME_CONFLICT', state=before, valid=True)]
    compare_results(entry, real, oracle)
    assert [turn['error_type'] for turn in real] == ['execution_response_mismatch', 'instance_state_mismatch']


def test_report_rescoring_and_files(tmp_path):
    out = tmp_path / 'bfcl'
    dataset.write(out)
    data = dataset.load(out)
    entry = data[('single_turn', 'simple')][0]
    truth = entry['ground_truth'][0]
    name, args = next(iter(truth.items()))
    text = f'[{name}(' + ', '.join(f'{key}={values[0]!r}' for key, values in args.items() if values[0] != '') + ')]'
    assert score_prompt(entry, text)['valid']
    prompt_dir = out / 'results' / 'prompt'
    prompt_dir.mkdir(parents=True)
    rows = [{'id': entry['id'], 'category': 'simple', 'output': text, 'valid': False, 'error_type': 'stale',
             'llm': {'client_ms': 210, 'output_tokens': 12}},
            {'id': data[('single_turn', 'irrelevance')][0]['id'], 'category': 'irrelevance',
             'output': 'None of the functions apply.', 'valid': False, 'llm': {'client_ms': 150}}]
    (prompt_dir / 'single_turn_simple.jsonl').write_text('\n'.join(json.dumps(row) for row in rows) + '\n')
    paths = report.write(out)
    names = {path.name for path in paths}
    assert {'table.csv', 'summary.csv', 'errors.csv', 'accuracy.svg', 'report.md', 'scores.json'} <= names
    scores = json.loads((out / 'score' / 'scores.json').read_text())
    assert scores['table']['prompt']['st_simple'] == 100.0 and scores['table']['prompt']['irrelevance'] == 100.0
    assert scores['table']['agent']['st_simple'] is None
    assert 'Llama-3.2-3B-Instruct' in (out / 'score' / 'report.md').read_text()


def test_runs_check_settings_per_tier_and_record_unreadable_replies(monkeypatch, tmp_path):
    from app.cli.bfcl import runner
    from app.core.config import settings
    out = tmp_path / 'bfcl'
    dataset.write(out)
    monkeypatch.setattr(settings, 'llama_base_url', '')
    with pytest.raises(SystemExit, match='LLAMA_BASE_URL'):
        runner.run(out, 'prompt')
    # The prompting tier never goes through the agents, so CHAT_STUB does not matter for it.
    monkeypatch.setattr(settings, 'llama_base_url', 'http://192.0.2.30:11434')
    monkeypatch.setattr(settings, 'chat_stub', True)
    with pytest.raises(SystemExit, match='CHAT_STUB'):
        runner.run(out, 'agent')

    async def not_json(_client, _entry):
        raise ValueError('Expecting value')
    monkeypatch.setattr(runner, 'prompt_call', not_json)
    runner.run(out, 'prompt', limit=1)
    rows = [json.loads(line) for path in (out / 'results' / 'prompt').glob('*.jsonl')
            for line in path.read_text().splitlines()]
    assert len(rows) == 12 and {row['error_type'] for row in rows} == {'api_error'}
    runner.run(out, 'prompt', limit=1)  # resumable: finished entries are skipped
    assert sum(len(path.read_text().splitlines()) for path in (out / 'results' / 'prompt').glob('*.jsonl')) == 12
