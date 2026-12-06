"""LLM inference performance statistics: recording, privacy, admin views, CSV and bar charts."""
# 【測試內容】LLM 推論效能統計：紀錄、隱私（不存訊息）、管理頁、CSV 與長條圖。

import csv
import io
import json
import xml.etree.ElementTree as ET
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select, text

from app.agent import chat as chat_module, registration_agent
from app.llm import llama, llm_metrics
from app.cli import llm_perf
from app.llm import perf_charts
from app.core.config import settings
from app.core.db import SessionLocal, engine
from app.core.models import LlmInferenceMetric
from app.cli.seed import uid
from conftest import signin

MAIN = uid('term/main')
LLAMA_URL = 'http://192.0.2.20:11434'
SIZE, VRAM = 2_561_000_078, 2_000_000_000
SECRET_MESSAGE = 'Please add CS101 section A for student zeta-unique-phrase'


@pytest.fixture(autouse=True)
def empty_metrics():
    with engine.begin() as conn:
        conn.execute(text('TRUNCATE llm_inference_metrics'))
    yield


def ollama_chat(content, **extra):
    return httpx.Response(200, json={
        'model': 'llama3.2:3b', 'created_at': '2026-12-02T12:00:00Z', 'done': True,
        'message': {'role': 'assistant', 'content': json.dumps(content)},
        'prompt_eval_count': 857, 'prompt_eval_cached_count': 845, 'prompt_eval_duration': 40_000_000,
        'eval_count': 41, 'eval_duration': 400_000_000, 'load_duration': 25_000_000,
        'total_duration': 480_000_000, **extra})


def ps_reply(size=SIZE, vram=VRAM):
    return httpx.Response(200, json={'models': [
        {'name': 'other:1b', 'model': 'other:1b', 'size': 1, 'size_vram': 1},
        {'name': 'llama3.2:3b', 'model': 'llama3.2:3b', 'size': size, 'size_vram': vram, 'context_length': 4096,
         'details': {'parameter_size': '3.2B', 'quantization_level': 'Q4_K_M'}}]})


def use_model(monkeypatch, chat_reply, ps=ps_reply):
    monkeypatch.setattr(settings, 'chat_stub', False)
    monkeypatch.setattr(settings, 'llama_base_url', LLAMA_URL)
    monkeypatch.setattr(settings, 'llama_api_style', 'ollama')
    monkeypatch.setattr(settings, 'llama_model', 'llama3.2:3b')
    seen = []

    async def send(self, request, *args, **kwargs):
        seen.append(request.url.path)
        if request.url.path == '/api/ps':
            response = ps()
        else:
            assert request.url.path == '/api/chat'
            response = chat_reply(request)
        response.request = request
        return response

    monkeypatch.setattr(httpx.AsyncClient, 'send', send)
    return seen


def add_reply(request):
    """Answer like the model: drop when the student says drop, otherwise add CS101 A."""
    message = json.loads(request.content)['messages'][1]['content']
    intent = 'drop_course' if 'drop' in message.lower() else 'add_course'
    return ollama_chat({'intent': intent, 'course': 'CS101', 'section': 'A', 'weekday': None,
                        'has_seats': False, 'negated': False, 'other_person': False, 'explicit_request': True})


def post_chat(client, message):
    return client.post('/api/v1/chat', json={'message': message, 'term_id': MAIN},
                       headers={'Idempotency-Key': str(uuid4())})


def metric_rows():
    with SessionLocal() as db:
        return list(db.scalars(select(LlmInferenceMetric).order_by(LlmInferenceMetric.occurred_at)))


def test_server_evidence_reports_stage_timings_and_tokens_per_second(monkeypatch):
    monkeypatch.setattr(settings, 'llama_api_style', 'ollama')
    evidence = llama.server_evidence(ollama_chat({}).json())
    assert evidence['prompt_eval_ms'] == 40 and evidence['eval_ms'] == 400 and evidence['load_ms'] == 25
    assert evidence['cached_prompt_tokens'] == 845 and evidence['output_tps'] == 102.5
    # Only the 12 computed tokens count, not the 845 reused from the KV cache.
    assert evidence['prompt_tps'] == 300.0
    older = llama.server_evidence({'model': 'llama3.2:3b', 'prompt_eval_count': 100, 'prompt_eval_duration': 0,
                                   'eval_count': 5})
    assert 'prompt_tps' not in older and 'output_tps' not in older and 'cached_prompt_tokens' not in older


def test_registration_agent_call_is_recorded_with_memory_and_without_the_message(client, monkeypatch):
    seen = use_model(monkeypatch, add_reply)
    signin(client)
    response = post_chat(client, SECRET_MESSAGE.replace(' for student zeta-unique-phrase', ''))
    assert response.status_code == 200, response.text
    llm = response.json()['agent']['llm']
    assert llm['output_tps'] == 102.5 and llm['client_ms'] >= 0 and llm['cached_prompt_tokens'] == 845
    assert seen == ['/api/chat', '/api/ps']
    [row] = metric_rows()
    assert (row.purpose, row.status, row.model, row.api_style) == ('english_intent', 'OK', 'llama3.2:3b', 'ollama')
    assert (row.prompt_tokens, row.cached_prompt_tokens, row.output_tokens) == (857, 845, 41)
    assert (row.load_ms, row.prompt_eval_ms, row.eval_ms, row.total_ms) == (25, 40, 400, 480)
    assert float(row.output_tps) == 102.5 and row.client_ms >= 0
    assert (row.model_bytes, row.vram_bytes, row.context_length) == (SIZE, VRAM, 4096)
    assert row.api_rss_bytes and row.api_rss_bytes > 10 * 1024 * 1024
    columns = {column.name for column in LlmInferenceMetric.__table__.columns}
    assert not columns & {'message', 'user_id', 'student_id', 'answer', 'request_id'}


def test_course_plan_calls_are_recorded_and_failures_keep_their_reason(client, monkeypatch):
    plan = {'tool': 'rules', 'keyword': None, 'department': None, 'school_code': None, 'weekday': None,
            'has_seats': False, 'sort': 'code', 'topic': None, 'track_code': None, 'target_count': 3,
            'available_times': []}
    use_model(monkeypatch, lambda _request: ollama_chat(plan, eval_count=60, load_duration=3_900_000_000))
    signin(client)
    assert client.post('/api/v1/chat', json={'message': '請問初選規則', 'term_id': MAIN}).status_code == 200

    def timeout(_request):
        raise httpx.ReadTimeout('slow')
    seen = use_model(monkeypatch, timeout)
    failed = post_chat(client, 'Please enroll me in CS101 A.')
    assert failed.status_code == 503 and failed.json()['details']['reason_code'] == 'LLAMA_TIMEOUT'
    assert '/api/ps' not in seen  # no extra request after a failure
    plan_row, failed_row = metric_rows()
    assert plan_row.purpose == 'course_plan' and plan_row.output_tokens == 60 and plan_row.load_ms == 3900
    assert (failed_row.purpose, failed_row.status) == ('english_intent', 'LLAMA_TIMEOUT')
    assert failed_row.client_ms is not None and failed_row.model_bytes is None and failed_row.output_tokens is None


def test_metrics_can_be_disabled_and_never_break_an_answer(client, monkeypatch):
    use_model(monkeypatch, add_reply)
    signin(client)
    monkeypatch.setattr(settings, 'llm_metrics_enabled', False)
    assert post_chat(client, 'Please add CS101 section A.').status_code == 200
    assert metric_rows() == []

    monkeypatch.setattr(settings, 'llm_metrics_enabled', True)
    original = llm_metrics.record

    def broken(*_args):
        raise RuntimeError('database down')
    monkeypatch.setattr(llm_metrics, 'record', broken)
    response = post_chat(client, 'Please drop CS101.')
    assert response.status_code == 200 and response.json()['mode'] == 'drop_course'

    # An Ollama server without /api/ps (or another server) still gets its call recorded.
    monkeypatch.setattr(llm_metrics, 'record', original)
    use_model(monkeypatch, add_reply, ps=lambda: httpx.Response(404))
    assert post_chat(client, 'Please add CS101 section A.').status_code == 200
    [row] = metric_rows()
    assert row.status == 'OK' and row.model_bytes is None and row.output_tokens == 41


def test_summary_splits_cold_starts_and_measures_prompt_speed_on_computed_tokens(monkeypatch):
    def row(purpose, client_ms, load, prompt, cached, prompt_ms, status='OK'):
        return {'purpose': purpose, 'status': status, 'client_ms': client_ms, 'total_ms': client_ms - 20,
                'load_ms': load, 'prompt_eval_ms': prompt_ms, 'eval_ms': 400, 'prompt_tokens': prompt,
                'cached_prompt_tokens': cached, 'output_tokens': 41, 'prompt_tps': None, 'output_tps': 100.0,
                'model_bytes': SIZE, 'vram_bytes': VRAM, 'ram_bytes': SIZE - VRAM, 'api_rss_bytes': 300 * 1048576}
    rows = [row('english_intent', 4800, 3900, 857, 0, 400),
            row('english_intent', 500, 25, 857, 845, 40), row('english_intent', 520, 30, 857, 845, 40),
            row('course_plan', 900, 30, 1209, 9, 240), row('course_plan', 950, 30, 1209, 1190, 20),
            {**row('course_plan', 45000, 0, 0, 0, 0, status='LLAMA_TIMEOUT'), 'model_bytes': None}]
    summary = {item['group']: item for item in llm_metrics.summarize(rows)}
    assert list(summary) == ['english_intent', 'course_plan', 'cold_start']
    english, plan, cold = summary['english_intent'], summary['course_plan'], summary['cold_start']
    assert (english['calls'], english['mean_client_ms'], english['mean_load_ms']) == (2, 510.0, 27.5)
    assert english['mean_prompt_tps'] is None and english['cache_hit_pct'] == 98.6  # 12 tokens: not a speed
    assert (plan['calls'], plan['failed'], plan['ok']) == (3, 1, 2)
    assert plan['mean_prompt_tps'] == 5000.0  # 1200 computed tokens in 240 ms; the cache hit is excluded
    assert plan['p95_client_ms'] == 950 and plan['mean_other_ms'] == 365.0
    assert (cold['label'], cold['calls'], cold['cold_starts'], cold['mean_load_ms']) == ('冷啟動（含載入模型）', 1, 1, 3900.0)
    rows[1] = {**rows[1], 'api_rss_bytes': 200 * 1048576}
    memory = llm_metrics.memory_overview(rows, vram_capacity_mb=8192, ram_capacity_mb=16384)
    assert {key: memory[key] for key in ('peak_model_mb', 'peak_vram_mb', 'peak_ram_mb', 'peak_api_rss_mb')} == {
        'peak_model_mb': 2442.4, 'peak_vram_mb': 1907.3, 'peak_ram_mb': 535.0, 'peak_api_rss_mb': 300.0}
    # Every successful call is one sample; the failed call is not.
    assert memory['vram'] == {'samples': 5, 'min_mb': 1907.3, 'mean_mb': 1907.3, 'peak_mb': 1907.3}
    assert memory['api_rss'] == {'samples': 5, 'min_mb': 200.0, 'mean_mb': 280.0, 'peak_mb': 300.0}
    assert memory['capacity']['vram_mb'] == 8192 and memory['capacity']['ram_mb'] == 16384
    assert memory['capacity']['api_host_mb'] == llm_metrics.host_ram_mb() > 0
    assert llm_metrics.memory_note(memory) == '78% 在 GPU'
    monkeypatch.setattr(settings, 'llm_host_vram_mb', 6144)
    monkeypatch.setattr(settings, 'llm_host_ram_mb', 0)
    assert llm_metrics.memory_overview(rows)['capacity'] | {'api_host_mb': None} == {
        'vram_mb': 6144, 'ram_mb': None, 'api_host_mb': None}
    assert llm_metrics.summarize([]) == []
    # A period without samples still reports the configured capacities.
    empty = llm_metrics.memory_overview([], vram_capacity_mb=8192, ram_capacity_mb=16384)
    assert empty['capacity']['vram_mb'] == 8192 and 'vram' not in empty and empty['peak_vram_mb'] is None
    assert '尚無資料' in parse_svg(perf_charts.memory_chart(empty))[1]


def parse_svg(document):
    root = ET.fromstring(document)
    ns = '{http://www.w3.org/2000/svg}'
    texts = [element.text for element in root.iter(ns + 'text')]
    titles = [element.text for element in root.iter(ns + 'title')]
    return root, texts, titles


def test_bar_charts_are_valid_svg_with_labels_legend_and_tooltips():
    summary = [
        {'group': 'english_intent', 'label': '英文加退選意圖', 'mean_load_ms': 25, 'mean_prompt_eval_ms': 40,
         'mean_eval_ms': 400, 'mean_other_ms': 35, 'mean_output_tps': 102.5, 'mean_prompt_tps': None},
        {'group': 'cold_start', 'label': '冷啟動（含載入模型）', 'mean_load_ms': 3900, 'mean_prompt_eval_ms': 400,
         'mean_eval_ms': 430, 'mean_other_ms': 30, 'mean_output_tps': 94.0, 'mean_prompt_tps': 2100.0}]
    root, texts, titles = parse_svg(perf_charts.latency_chart(summary))
    assert root.get('role') == 'img' and int(root.get('width')) == perf_charts.WIDTH
    assert all(name in texts for name in perf_charts.LATENCY_SERIES)  # legend for four series, once
    assert texts.count('模型載入') == 1
    assert '500 ms' in texts and '4,760 ms' in texts  # one total label per bar
    assert any(title and '提示處理：40 ms' in title for title in titles)
    assert '冷啟動耗時（ms，模型從磁碟載入）' in texts  # separate scale, no second axis
    assert not any(element.get('fill') in perf_charts.SERIES for element in root.iter('{http://www.w3.org/2000/svg}text'))

    # One group only reused the cached prompt: the second panel shows the cache hit rate instead of
    # a prompt speed that could not be measured for it.
    summary[0]['cache_hit_pct'], summary[1]['cache_hit_pct'] = 98.6, 1.8
    _root, texts, _titles = parse_svg(perf_charts.speed_chart(summary))
    assert '102.5 tok/s' in texts and '提示詞 KV 快取命中率（%）' in texts and '99%' in texts and '2%' in texts
    assert '2,100.0 tok/s' not in texts and not any('未量測' in (line or '') for line in texts)
    summary[0]['mean_prompt_tps'] = 4700.0  # every group processed full prompts: prompt speed panel
    _root, texts, _titles = parse_svg(perf_charts.speed_chart(summary))
    assert '4,700.0 tok/s' in texts and '2,100.0 tok/s' in texts and '提示處理速度（prompt tokens/s）' in texts
    assert '生成速度' not in texts  # single series per panel: the title names it, no legend

    same = {'samples': 31, 'min_mb': 2442.4, 'mean_mb': 2442.4, 'peak_mb': 2442.4}
    memory = {'model': same, 'vram': same, 'ram': {'samples': 31, 'min_mb': 0.0, 'mean_mb': 0.0, 'peak_mb': 0.0},
              'api_rss': {'samples': 31, 'min_mb': 113.1, 'mean_mb': 115.4, 'peak_mb': 116.7},
              'capacity': {'vram_mb': 8192, 'ram_mb': 16384, 'api_host_mb': None},
              'peak_model_mb': 2442.4, 'peak_vram_mb': 2442.4}
    root, texts, titles = parse_svg(perf_charts.memory_chart(memory, note='100% 在 GPU'))
    # A meter per row: peak use against the capacity, with the sample count and min / mean / peak.
    assert '2,442 / 8,192 MB · 30%' in texts and '0 / 16,384 MB · 0%' in texts
    assert '31 次取樣皆為 2,442 MB' in texts and '31 次取樣：最小 113 · 平均 115 · 峰值 117 MB' in texts
    assert '117 MB（無法讀取主機容量）' in texts and '使用量（峰值）' in texts and '最大容量' in texts
    assert any('GPU VRAM 8,192 MB、系統 RAM 16,384 MB' in (line or '') for line in texts)
    assert any('VRAM 容量 8,192 MB（30%）' in (title or '') for title in titles)
    assert any(element.get('fill') == perf_charts.TRACK for element in root.iter('{http://www.w3.org/2000/svg}g'))
    _root, texts, _titles = parse_svg(perf_charts.memory_chart({**memory, 'capacity': {}}, include_api=False))
    assert '2,442 MB（未設定 LLM_HOST_VRAM_MB）' in texts and not any('API' in (line or '') for line in texts[3:])
    assert '尚無資料' in parse_svg(perf_charts.memory_chart({}))[1]
    _root, texts, _titles = parse_svg(perf_charts.latency_chart([]))
    assert '尚無資料' in texts
    assert perf_charts.nice_ticks(959) == [0, 200, 400, 600, 800, 1000]


def test_admin_views_csv_and_charts(client, monkeypatch):
    use_model(monkeypatch, add_reply)
    signin(client)
    assert post_chat(client, SECRET_MESSAGE).status_code == 200
    assert client.get('/api/v1/admin/llm-metrics').status_code == 403  # students cannot read statistics
    signin(client, 'admin')
    monkeypatch.setattr(settings, 'llm_host_vram_mb', 8192)
    monkeypatch.setattr(settings, 'llm_host_ram_mb', 16384)
    data = client.get('/api/v1/admin/llm-metrics?days=7').json()
    assert data['memory']['capacity']['vram_mb'] == 8192 and data['memory']['capacity']['ram_mb'] == 16384
    assert data['memory']['vram'] == {'samples': 1, 'min_mb': 1907.3, 'mean_mb': 1907.3, 'peak_mb': 1907.3}
    assert '1,907 / 8,192 MB · 23%' in client.get('/api/v1/admin/llm-metrics/charts/memory.svg').text
    assert data['enabled'] is True and data['days'] == 7 and data['model'] == 'llama3.2:3b'
    [summary] = data['summary']
    assert summary['group'] == 'english_intent' and summary['label'] == '英文加退選意圖' and summary['calls'] == 1
    assert data['memory']['peak_model_mb'] == 2442.4 and data['recent'][0]['ram_bytes'] == SIZE - VRAM

    exported = client.get('/api/v1/admin/llm-metrics/export.csv?days=7')
    assert exported.status_code == 200 and exported.headers['content-type'].startswith('text/csv')
    assert 'attachment' in exported.headers['content-disposition']
    body = exported.content.decode('utf-8-sig')
    assert 'zeta-unique-phrase' not in body and 'CS101' not in body
    [row] = list(csv.DictReader(io.StringIO(body)))
    assert row['purpose'] == 'english_intent' and row['output_tokens'] == '41' and row['vram_bytes'] == str(VRAM)

    for name in ('latency', 'speed', 'memory'):
        chart = client.get(f'/api/v1/admin/llm-metrics/charts/{name}.svg?days=30')
        assert chart.status_code == 200 and chart.headers['content-type'] == 'image/svg+xml'
        parse_svg(chart.text)
    assert client.get('/api/v1/admin/llm-metrics/charts/other.svg').status_code == 422
    assert client.get('/api/v1/admin/llm-metrics?days=0').status_code == 422


@pytest.fixture
def anyio_backend():
    return 'asyncio'


@pytest.mark.anyio
async def test_benchmark_uses_agent_prompts_and_writes_csv_charts_and_report(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, 'llama_base_url', LLAMA_URL)
    monkeypatch.setattr(settings, 'llama_api_style', 'ollama')
    monkeypatch.setattr(settings, 'llama_model', 'llama3.2:3b')
    calls = []

    def handler(request):
        if request.url.path == '/api/generate':
            calls.append(('unload', json.loads(request.content)))
            return httpx.Response(200, json={'done': True})
        if request.url.path == '/api/ps':
            return ps_reply(vram=SIZE)
        if request.url.path == '/api/version':
            return httpx.Response(200, json={'version': '0.40.18'})
        if request.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': 'llama3.2:3b'}]})
        body = json.loads(request.content)
        cold = calls and calls[-1][0] == 'unload'  # the model was just unloaded
        system = body['messages'][0]['content']
        calls.append(('chat', system, body['options']['num_predict']))
        # Like Ollama: a new first line leaves only the chat template's opening tokens cached.
        cached = 15 if system.startswith('Benchmark request ') else 845
        return ollama_chat({'intent': 'greeting'}, prompt_eval_cached_count=cached, prompt_eval_duration=170_000_000,
                           **({'load_duration': 4_000_000_000} if cold else {}))

    transport = httpx.MockTransport(handler)
    rows = await llm_perf.benchmark(2, 2, transport=transport)
    # Two cold starts, each right after an unload, then two rounds over the scenarios.
    assert [call[0] for call in calls[:4]] == ['unload', 'chat', 'unload', 'chat']
    assert calls[0] == ('unload', {'model': 'llama3.2:3b', 'keep_alive': 0})
    sent = [call[1] for call in calls if call[0] == 'chat']
    # --cache miss (default): a unique first line defeats the KV cache, the agent prompt follows intact.
    assert all(prompt.startswith('Benchmark request ') for prompt in sent) and len(set(sent)) == len(sent)
    assert {prompt.split('\n', 1)[1] for prompt in sent} == {registration_agent.SYSTEM_PROMPT, chat_module.planner_prompt({})}
    assert {call[2] for call in calls if call[0] == 'chat'} == {160, 320}
    assert len(rows) == 2 + 2 * len(llm_perf.SCENARIOS) and all(row['status'] == 'OK' for row in rows)
    assert [row['scenario'] for row in rows[:2]] == ['cold_start', 'cold_start'] and rows[2]['load_ms'] == 25
    assert rows[0]['load_ms'] == 4000 and rows[0]['ram_bytes'] == 0 and rows[0]['cache_mode'] == 'miss'
    calls.clear()
    reused = await llm_perf.benchmark(1, 0, cache='reuse', transport=transport)
    assert {call[1] for call in calls} == {registration_agent.SYSTEM_PROMPT, chat_module.planner_prompt({})}
    assert len(reused) == len(llm_perf.SCENARIOS) and reused[0]['cache_mode'] == 'reuse'

    info = await llm_perf.server_info(transport=transport)
    assert info['server_version'] == '0.40.18' and info['quantization'] == 'Q4_K_M'
    summary = llm_metrics.summarize(rows, key='scenario', labels={row['scenario']: row['label'] for row in rows})
    paths = llm_perf.write_report(tmp_path, 'llm-benchmark', rows, summary, llm_metrics.memory_overview(rows),
                                  title='T', scope='S', info=info, group_key='scenario', include_api=False)
    assert sorted(path.name for path in paths) == sorted(
        f'llm-benchmark-{name}' for name in ('raw.csv', 'summary.csv', 'latency.svg', 'speed.svg', 'memory.svg',
                                             'report.md'))
    raw = list(csv.DictReader((tmp_path / 'llm-benchmark-raw.csv').open(encoding='utf-8')))
    assert len(raw) == len(rows) and raw[2]['label'] == '英文 · 加選' and raw[2]['cached_prompt_tokens'] == '15'
    assert raw[2]['cache_mode'] == 'miss' and raw[2]['prompt_tps'] == '4952.9'  # 842 tokens in 170 ms
    groups = [row['group'] for row in csv.DictReader((tmp_path / 'llm-benchmark-summary.csv').open(encoding='utf-8'))]
    assert groups[-1] == 'cold_start' and len(groups) == len(llm_perf.SCENARIOS) + 1
    report = (tmp_path / 'llm-benchmark-report.md').read_text(encoding='utf-8')
    assert 'Q4_K_M' in report and '0.40.18' in report and '![平均耗時拆解](llm-benchmark-latency.svg)' in report
    assert '| 冷啟動（含載入模型） | 2 | 2 | 2 |' in report
    # Every group processed full prompts: prompt speed in the table and in the speed chart.
    assert '| 提示 tok/s |' in report and '| 4,952.9 | 102.5 |' in report
    assert '提示處理速度（prompt tokens/s）' in (tmp_path / 'llm-benchmark-speed.svg').read_text(encoding='utf-8')
    assert '模型主機容量未設定' in report and '| 其中 GPU VRAM（size_vram） | 14 |' in report
    for name in ('latency', 'speed', 'memory'):
        parse_svg((tmp_path / f'llm-benchmark-{name}.svg').read_text(encoding='utf-8'))


def test_export_command_writes_recorded_calls(client, monkeypatch, tmp_path, capsys):
    use_model(monkeypatch, add_reply)
    signin(client)
    for message in ('Please add CS101 section A.', 'Please drop CS101.'):
        assert post_chat(client, message).status_code == 200
    llm_perf.cli(['export', '--days', '7', '--out', str(tmp_path)])
    printed = capsys.readouterr().out.split()
    assert len(printed) == 6 and all(path.startswith(str(tmp_path)) for path in printed)
    raw = list(csv.DictReader((tmp_path / 'llm-agent-calls-raw.csv').open(encoding='utf-8')))
    assert [row['purpose'] for row in raw] == ['english_intent', 'english_intent']
    report = (tmp_path / 'llm-agent-calls-report.md').read_text(encoding='utf-8')
    assert 'API 程序常駐記憶體' in report
    # The agents hit the KV cache every time: no prompt speed column, the chart shows the hit rate.
    assert '提示 tok/s |' not in report.split('## 記憶體')[0] and '| 99% | 41 | 102.5 |' in report
    speed = (tmp_path / 'llm-agent-calls-speed.svg').read_text(encoding='utf-8')
    assert '提示詞 KV 快取命中率（%）' in speed and '未量測' not in speed
    with engine.begin() as conn:
        conn.execute(text('TRUNCATE llm_inference_metrics'))
    with pytest.raises(SystemExit, match='No agent calls'):
        llm_perf.cli(['export', '--out', str(tmp_path)])
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(LlmInferenceMetric)) == 0


def test_out_of_range_values_and_formula_text_do_not_break_records_or_csv(client, monkeypatch):
    # A near-zero duration gives an absurd speed; the row is still stored without it.
    llm_metrics.record('english_intent', {'client_ms': 12, 'prompt_tps': 3.5e12, 'output_tps': 101.0,
                                          'output_tokens': 2 ** 40, 'server_model': '=HYPERLINK("x")'}, 'OK')
    [row] = metric_rows()
    assert row.prompt_tps is None and row.output_tokens is None and float(row.output_tps) == 101.0
    assert row.client_ms == 12 and row.model == '=HYPERLINK("x")'
    signin(client, 'admin')
    body = client.get('/api/v1/admin/llm-metrics/export.csv').content.decode('utf-8-sig')
    assert next(csv.DictReader(io.StringIO(body)))['model'] == "'=HYPERLINK(\"x\")"
    # The admin page shows the capacities for a period without calls.
    monkeypatch.setattr(settings, 'llm_host_vram_mb', 8192)
    with engine.begin() as conn:
        conn.execute(text('TRUNCATE llm_inference_metrics'))
    data = client.get('/api/v1/admin/llm-metrics').json()
    assert data['summary'] == [] and data['memory']['capacity']['vram_mb'] == 8192


def test_cli_rejects_out_of_range_numbers_briefly(capsys):
    for argv in (['benchmark', '--cold', '500'], ['benchmark', '--runs', '0'], ['export', '--days', 'x']):
        with pytest.raises(SystemExit):
            llm_perf.cli(argv)
        error = capsys.readouterr().err
        assert 'expected an integer from' in error and '199' not in error
