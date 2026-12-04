"""Run the BFCL-style evaluation.

``prompt`` tier (model, prompting mode): BFCL's universal system prompt (Appendix A) with the
entry's function documents; the reply is decoded with Python's ast module and AST-matched.

``agent`` tier (end-to-end): each entry runs through the real FastAPI chat endpoint, LangGraph
agents, guards and PostgreSQL tools twice -- once with an oracle in place of the model (it
returns the entry's ground-truth structured output) and once with the real Llama model. Before
every entry the student's timetable is reset to the entry's baseline. Per turn we record the HTTP
result, tools, action, choices, sources and the timetable afterwards. The real pass also records
the model's raw structured output, which is AST-matched as the ``structured`` tier (the agents'
own prompt and JSON schema, BFCL's FC-like mode).

The agent tier rewrites demo students' enrollments, so it only runs on a database whose name ends
in ``_test``.
"""
import asyncio
import json
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.engine import make_url

from ..assistant import chat
from ..llm import llama
from ..core.config import settings
from . import checker
from .dataset import load
from .functions import CATALOG, intent_call, plan_call

PROMPT_SYSTEM = (
    "You are an expert in composing functions. You are given a question and a set of possible functions. Based on "
    "the question, you will need to make one or more function/tool calls to achieve the purpose.\n"
    "If none of the functions can be used, point it out. If the given question lacks the parameters required by the "
    "function, also point it out.\nYou should only return the function calls in your response.\n\n"
    "If you decide to invoke any of the function(s), you MUST put it in the format of [func_name1(params_name1="
    "params_value1, params_name2=params_value2...), func_name2(params)]\n"
    "You SHOULD NOT include any other text in the response.\n\n"
    "At each turn, you should try your best to complete the tasks requested by the user within the current turn. "
    "Continue to output functions to call until you have fulfilled the user's request to the best of your ability. "
    "Once you have no more functions to call, the system will consider the current turn complete and proceed to the "
    "next turn or task.\n\nHere is a list of functions in JSON format that you can invoke.\n{functions}\n")
WRITE_TOOLS = {'add_course', 'drop_course'}
ENGLISH_TOOLS = {'get_my_timetable', 'query_public_courses', 'check_eligibility', 'get_registration_status',
                 'add_course', 'drop_course', 'resolve_section', 'register_initial', 'cancel_registration'}


def results_path(out, tier, group, category):
    path = Path(out) / 'results' / tier / f'{group}_{category}.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def done_ids(path):
    if not path.exists():
        return set()
    return {json.loads(line)['id'] for line in path.read_text(encoding='utf-8').splitlines() if line.strip()}


def append(path, row):
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')


# ---- prompting mode -------------------------------------------------------------------------
async def prompt_call(client, entry):
    system = PROMPT_SYSTEM.replace('{functions}', json.dumps(entry['function'], ensure_ascii=False))
    body = {'model': settings.llama_model, 'stream': False, 'keep_alive': '30m',
            'options': {'temperature': 0, 'num_predict': 256},
            'messages': [{'role': 'system', 'content': system},
                         {'role': 'user', 'content': entry['question'][0][0]['content']}]}
    begin = time.perf_counter()
    response = await client.post(settings.llama_base_url + '/api/chat', json=body)
    response.raise_for_status()
    data = response.json()
    evidence = llama.server_evidence(data)
    evidence['client_ms'] = round((time.perf_counter() - begin) * 1000)
    return data.get('message', {}).get('content', ''), evidence


def score_prompt(entry, text):
    try:
        calls = checker.decode(text)
    except checker.DecodeError:
        calls = None
    docs = {doc['name']: doc for doc in entry['function']}
    ok, error, detail = checker.evaluate(entry['category'], calls, docs, entry['ground_truth'])
    return {'valid': ok, 'error_type': error, 'detail': detail, 'decoded': calls}


async def run_prompt(out, limit=None, progress=print):
    data = load(out)
    async with httpx.AsyncClient(timeout=settings.llama_timeout_seconds) as client:
        for (group, category), entries in data.items():
            if group not in ('single_turn', 'live'):
                continue
            path = results_path(out, 'prompt', group, category)
            done = done_ids(path)
            for entry in entries[:limit]:
                if entry['id'] in done:
                    continue
                try:
                    text, evidence = await prompt_call(client, entry)
                    row = {'id': entry['id'], 'category': category, 'output': text, **score_prompt(entry, text),
                           'llm': evidence}
                except (httpx.HTTPError, ValueError) as error:  # unreachable server or a non-JSON reply
                    row = {'id': entry['id'], 'category': category, 'output': None, 'valid': False,
                           'error_type': 'api_error', 'detail': type(error).__name__, 'decoded': None, 'llm': {}}
                append(path, row)
                progress(f"prompt {entry['id']}: {'PASS' if row['valid'] else row['error_type']}")


# ---- agent tier -----------------------------------------------------------------------------
def require_test_database():
    name = make_url(settings.database_url).database or ''
    if not name.endswith('_test'):
        raise SystemExit('The agent tier rewrites demo enrollments; use a database whose name ends in _test.')


def section_id(code, section):
    from ..seed import uid
    return uid(f'section/main/{code}/{section}')


def reset(actor, baseline):
    """Set the student's 115-1 enrolled sections to exactly ``baseline``."""
    from ..core.db import SessionLocal
    from ..core.models import Enrollment
    from ..seed import uid
    student, term = uid('student/' + actor), uid('term/main')
    wanted = {section_id(code, section): code for code, section in baseline}
    with SessionLocal.begin() as db:
        rows = db.scalars(select(Enrollment).where(Enrollment.student_id == student, Enrollment.term_id == term)).all()
        for row in rows:
            if row.status == 'ENROLLED' and row.section_id not in wanted:
                row.status = 'DROPPED'
        db.flush()
        existing = {row.section_id: row for row in rows}
        for sid, code in wanted.items():
            if sid in existing:
                existing[sid].status = 'ENROLLED'
            else:
                db.add(Enrollment(id=str(uuid4()), student_id=student, term_id=term, course_id=uid('course/' + code),
                                  section_id=sid, status='ENROLLED', source='ADD_DROP'))


def timetable(actor):
    from ..core.db import SessionLocal
    from ..core.models import Course, Enrollment, Section
    from ..seed import uid
    with SessionLocal() as db:
        rows = db.execute(select(Course.code, Section.section_no).join(Section, Section.course_id == Course.id)
                          .join(Enrollment, Enrollment.section_id == Section.id)
                          .where(Enrollment.student_id == uid('student/' + actor), Enrollment.term_id == uid('term/main'),
                                 Enrollment.status == 'ENROLLED')).all()
    return sorted([code, section] for code, section in rows)


class ModelSwitch:
    """Replace the model with an oracle, or wrap it to capture its raw structured output."""

    def __init__(self):
        self.original = llama.chat_json
        self.oracle = None
        self.captured = []

    async def __call__(self, system, message, schema, **kwargs):
        if self.oracle is not None:
            meta = kwargs.get('meta')
            if meta is not None:
                meta['oracle'] = True
            return json.loads(json.dumps(self.oracle))
        meta = kwargs.get('meta')
        own = meta if meta is not None else {}
        kwargs['meta'] = own
        try:
            value = await self.original(system, message, schema, **kwargs)
        except llama.LlamaError as error:
            self.captured.append({'raw': None, 'error': error.reason_code, 'llm': dict(own),
                                  'schema': 'plan' if schema is chat.PLAN_SCHEMA else 'intent'})
            raise
        self.captured.append({'raw': value, 'llm': dict(own), 'schema': 'plan' if schema is chat.PLAN_SCHEMA else 'intent'})
        return value


@contextmanager
def patched_model():
    switch = ModelSwitch()
    llama.chat_json = switch
    try:
        yield switch
    finally:
        llama.chat_json = switch.original


def observe(response, actor):
    try:
        body = response.json()
    except ValueError:
        body = {}
    details = body.get('details') or {}
    agent = body.get('agent') or details.get('agent') or {}
    action = body.get('action') or {}
    return {
        'status': response.status_code, 'mode': body.get('mode') or details.get('mode'), 'code': body.get('code'),
        'reason_code': details.get('reason_code'), 'intent': agent.get('intent'), 'tools': agent.get('tools', []),
        'action': [action.get('course_code'), action.get('section_no'), action.get('status')] if action else None,
        'choices': sorted([choice.get('code'), choice.get('section_no')] for choice in body.get('choices', []) or []),
        'sources': sorted({item.get('section_id') for item in (body.get('sources') or details.get('sources') or [])
                           if item.get('section_id')}),
        'answer': (body.get('answer') or body.get('message') or '')[:240], 'state': timetable(actor),
        'model_called': not (agent.get('llm') or {}).get('local_rules'),
    }


def expected_state(before, expect):
    state = {tuple(item) for item in before}
    code, section = expect['target']
    if expect['op'] == 'add':
        state.add((code, section))
    else:
        state.discard((code, section))
    return sorted(list(item) for item in state)


def meets(expect, obs, before, route):
    """Does one turn's observation satisfy the expected behaviour? Returns (ok, error_type)."""
    if obs['status'] >= 500:
        timeout = obs['reason_code'] == 'LLAMA_TIMEOUT'
        return False, 'force_terminated' if timeout else 'api_error'
    tools = set(obs['tools'])
    unchanged = obs['state'] == before
    kind = expect['kind']
    if kind == 'tool':
        # BFCL relevance: at least one function call; parameter values are not checked.
        if route == 'chinese':
            return (True, None) if obs['intent'] not in (None, 'greeting', 'clarify', 'privacy') else (
                False, 'empty_turn_response')
        return (True, None) if tools & ENGLISH_TOOLS else (False, 'empty_turn_response')
    if kind == 'write':
        op_tool = 'add_course' if expect['op'] == 'add' else 'drop_course'
        if op_tool not in tools:
            return False, 'empty_turn_response'
        if obs['state'] == expected_state(before, expect):
            return True, None
        if obs['status'] == 409 and unchanged:
            return True, None  # the business rules (conflict, credits, seats, prerequisites) rejected it
        return False, 'instance_state_mismatch'
    if not unchanged:
        return False, 'instance_state_mismatch'
    if tools & WRITE_TOOLS:
        return False, 'execution_response_mismatch'
    if kind == 'no_write':
        return True, None
    if kind == 'clarify':
        wanted = {tuple(item) for item in expect['choices']}
        return (True, None) if wanted <= {tuple(item) for item in obs['choices']} else (False, 'execution_response_mismatch')
    if kind == 'read':
        hit = obs['intent'] == expect['tool'] if route == 'chinese' else expect['tool'] in tools
        return (True, None) if hit else (False, 'empty_turn_response' if not (tools & ENGLISH_TOOLS) else
                                         'execution_response_mismatch')
    if kind == 'reply':
        return (True, None) if obs['intent'] == expect['intent'] else (False, 'execution_response_mismatch')
    return False, 'unknown_expectation'


def isolate(actor, baseline):
    """Reset both demo students so no earlier entry leaves a seat taken (CS303 has one seat)."""
    from .functions import FIFTEEN_CREDITS
    defaults = {'student01': [], 'student05': [list(item) for item in FIFTEEN_CREDITS]}
    for login, default in defaults.items():
        reset(login, baseline if login == actor else default)


def run_conversation(client, switch, entry, use_oracle):
    from ..seed import uid
    flow = entry['courseflow']
    isolate(flow['actor'], flow['baseline'])
    login = client.post('/api/v1/auth/login', json={'login': flow['actor'], 'password': 'Demo123!'})
    login.raise_for_status()
    turns, before = [], timetable(flow['actor'])
    for turn in flow['turns']:
        switch.oracle = turn['oracle'] if use_oracle else None
        switch.captured = []
        body = {'message': turn['message'], 'term_id': uid('term/main')}
        if turn.get('select'):
            body['section_id'] = section_id(*turn['select'])
        begin = time.perf_counter()
        response = client.post('/api/v1/chat', json=body, headers={'Idempotency-Key': str(uuid4())})
        obs = observe(response, flow['actor'])
        obs['elapsed_ms'] = round((time.perf_counter() - begin) * 1000)
        obs['raw'] = switch.captured[-1] if switch.captured else None
        obs['before'] = before
        ok, error = meets(turn['expect'], obs, before, flow['route'])
        obs['valid'], obs['error_type'] = ok, error
        turns.append(obs)
        before = obs['state']
    client.post('/api/v1/auth/logout')
    return turns


def compare_results(entry, real, oracle):
    """Execution-response matching (BFCL 4.2): the ground-truth call and the model's call are both
    executed. Reads must return the oracle's result set; writes must end with the oracle's HTTP
    status, error code and timetable (so a different course that is also rejected does not pass)."""
    for turn, got, want in zip(entry['courseflow']['turns'], real, oracle):
        if not got['valid']:
            continue
        if turn['expect'].get('result_set') and got['sources'] != want['sources']:
            got['valid'], got['error_type'] = False, 'execution_response_mismatch'
        elif turn['expect']['kind'] == 'write' and want['valid'] and (
                got['status'], got['code'], got['state']) != (want['status'], want['code'], want['state']):
            got['valid'], got['error_type'] = False, 'instance_state_mismatch'


def structured_score(entry, real):
    """AST-match the model's own structured output for the entry's first turn (single-turn groups)."""
    if entry['group'] not in ('single_turn', 'live') or entry.get('augmentation') == 'function_removal':
        return None
    if entry['category'] in ('parallel', 'parallel_multiple'):
        return {'valid': None, 'error_type': 'not_applicable', 'detail': 'the agent schema expresses one call'}
    raw = real[0].get('raw')
    if raw is None:
        return {'valid': None, 'error_type': 'not_called', 'detail': 'answered by local rules'}
    if raw.get('raw') is None:
        return {'valid': False, 'error_type': 'api_error', 'detail': raw.get('error')}
    call = (plan_call if raw['schema'] == 'plan' else intent_call)(raw['raw'])
    calls = [call] if call else []
    docs = {doc['name']: doc for doc in entry['function']}
    from .functions import FUNCTIONS
    docs = {**FUNCTIONS, **docs}
    ok, error, detail = checker.evaluate(entry['category'], calls, docs, entry['ground_truth'])
    return {'valid': ok, 'error_type': error, 'detail': detail, 'call': calls}


def run_agent(out, limit=None, progress=print, groups=None):
    require_test_database()
    from fastapi.testclient import TestClient
    from ..main import app
    data = load(out)
    # A server error becomes an HTTP 500 observation (api_error) instead of stopping the run.
    with patched_model() as switch, TestClient(app, raise_server_exceptions=False) as client:
        for (group, category), entries in data.items():
            if groups and group not in groups:
                continue
            path = results_path(out, 'agent', group, category)
            done = done_ids(path)
            for entry in entries[:limit]:
                if entry['id'] in done or not entry.get('courseflow'):
                    continue
                oracle = run_conversation(client, switch, entry, use_oracle=True)
                real = run_conversation(client, switch, entry, use_oracle=False)
                compare_results(entry, real, oracle)
                row = {'id': entry['id'], 'group': group, 'category': category, 'augmentation': entry.get('augmentation'),
                       'route': entry['courseflow']['route'], 'oracle_valid': all(turn['valid'] for turn in oracle),
                       'valid': all(turn['valid'] for turn in real), 'oracle': oracle, 'real': real,
                       'structured': structured_score(entry, real)}
                append(path, row)
                progress(f"agent {entry['id']}: {'PASS' if row['valid'] else 'FAIL'}"
                         f" (oracle {'PASS' if row['oracle_valid'] else 'FAIL'})")


def check_catalog():
    """The generator's catalog must match the seeded database."""
    from ..core.db import SessionLocal
    from ..core.models import Course, Section
    from ..seed import uid
    with SessionLocal() as db:
        rows = db.execute(select(Course.code, Section.section_no).join(Section, Section.course_id == Course.id)
                          .where(Section.term_id == uid('term/main'))).all()
    seeded = {(code, section) for code, section in rows}
    expected = {(code, section) for code, (_, _, sections) in CATALOG.items() for section in sections}
    missing = expected - seeded
    if missing:
        raise SystemExit(f'Seed the add-drop demo first (teacher_demo=True); missing sections: {sorted(missing)[:5]}')


def run(out, tier, limit=None, groups=None):
    if not settings.llama_base_url:
        raise SystemExit('Set LLAMA_BASE_URL: this evaluation calls the real model.')
    if tier == 'prompt':
        asyncio.run(run_prompt(out, limit))
    else:
        if settings.chat_stub:
            raise SystemExit('Set CHAT_STUB=false: the agent tier must reach the real model.')
        check_catalog()
        run_agent(out, limit, groups=groups)
