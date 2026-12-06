"""LLM inference performance reports: CSV files, SVG bar charts and a Markdown summary.

Usage (inside the API container, or the host .venv with LLAMA_BASE_URL set):
  python -m app.cli.llm_perf benchmark --runs 100 --cold 100 --out /tmp/llm-perf
  python -m app.cli.llm_perf export --days 30 --out /tmp/llm-perf

``benchmark`` sends fixed sample questions through the agents' real system prompts and JSON
schemas (English add/drop intents and Chinese query plans) and needs no database. By default
(``--cache miss``) each request starts with a unique line, so Ollama cannot reuse the KV cache
and processes the whole system prompt every time: prompt speed is measured on every call.
``--cache reuse`` sends the prompts unchanged, as the agents do, and mostly hits the cache.
``--cold N`` unloads the model (Ollama keep_alive 0) before each of N extra calls to measure
cold starts.
``export`` reads the calls the agents recorded in llm_inference_metrics while students used
the assistants. Both write:

  <prefix>-raw.csv        one row per call
  <prefix>-summary.csv    averages, p50/p95, tokens/s and peak memory per group
  <prefix>-latency.svg    stacked bars: model load, prompt evaluation, generation, other
  <prefix>-speed.svg      output and prompt tokens per second (two panels, no shared axis)
  <prefix>-memory.svg     peak GPU VRAM, system RAM and API process RSS against each capacity,
                          with the sample count and min / mean / peak
  <prefix>-report.md      the summary table and the charts

Ollama does not report the model host's hardware: give its capacity with LLM_HOST_VRAM_MB /
LLM_HOST_RAM_MB or --host-vram-mb / --host-ram-mb (MB). The API host's RAM is read from
/proc/meminfo.

The output holds no student message, answer or user identifier. The image's /app is read-only
for the API user, so the default output directory is the system temporary directory.
"""
# 【檔案用途】LLM 推論效能報表：輸出 CSV、SVG 長條圖與 Markdown 報告。
#   export     匯出學生實際使用時的推論紀錄
#   benchmark  用兩個 Agent 的真實提示詞跑固定題目（含冷啟動）
# 【執行方式】sudo docker compose exec api python -m app.cli.llm_perf export --days 30 --out /tmp/llm-perf

import argparse
import asyncio
import json
import platform
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from ..llm import llama, llm_metrics, perf_charts
from ..core.config import settings

BENCHMARK_PREFIX, EXPORT_PREFIX = 'llm-benchmark', 'llm-agent-calls'
# Public sample questions; no student data. The Chinese planner receives the same masked form.
SCENARIOS = (
    ('english_add', '英文 · 加選', 'english_intent', 'Please add CS101 section A.'),
    ('english_drop', '英文 · 退選', 'english_intent', 'Get me out of CS201 A asap.'),
    ('english_timetable', '英文 · 查課表', 'english_intent', 'Show my timetable.'),
    ('plan_query', '中文 · 查課', 'course_plan', '電子系星期二有哪些還有空位的課？'),
    ('plan_recommend', '中文 · 研究推薦', 'course_plan', '我的研究方向是大語言模型，請推薦三門課。'),
    ('plan_status', '中文 · 選課時程', 'course_plan', '加退選什麼時候截止？'),
)
COLD = ('cold_start', '冷啟動（含載入模型）', 'english_intent', 'Please add CS101 section A.')
BENCHMARK_FIELDS = ('run', 'scenario', 'label', 'cache_mode', *llm_metrics.RAW_FIELDS)


# 取得某個 Agent 用的系統提示詞、JSON Schema 與最大 token 數。
def prompts(purpose):
    from ..agent import chat, registration_agent  # imported lazily: they load LangGraph
    if purpose == 'english_intent':
        return registration_agent.SYSTEM_PROMPT, registration_agent.INTENT_SCHEMA, 160
    if purpose == 'chinese_intent':
        return registration_agent.CHINESE_PROMPT, registration_agent.INTENT_SCHEMA, 160
    return chat.planner_prompt({}), chat.PLAN_SCHEMA, 320


# 請 Ollama 把模型移出記憶體，下一次呼叫就是冷啟動。
async def unload_model(*, transport=None):
    """Ask Ollama to drop the model from memory so the next call has to load it again."""
    async with httpx.AsyncClient(timeout=30, transport=transport) as client:
        response = await client.post(settings.llama_base_url + '/api/generate',
                                     json={'model': settings.llama_model, 'keep_alive': 0})
    response.raise_for_status()


# 模型伺服器資訊（版本、模型、API 類型）。
async def server_info(*, transport=None):
    info = {'model': settings.llama_model, 'api_style': settings.llama_api_style}
    status = await llama.server_status(transport=transport)
    info['server_version'] = status.get('server_version')
    memory = await llm_metrics.memory_snapshot(transport=transport)
    info.update({key: memory.get(key) for key in ('parameter_size', 'quantization', 'context_length')})
    return {key: value for key, value in info.items() if value is not None}


# 在提示詞最前面加一行唯一文字，讓 Ollama 無法重用快取（量到完整處理的耗時）。
def fresh_prompt(system):
    """A unique first line: Ollama reuses the KV cache only for an identical prefix, so the whole
    system prompt is processed again (only the chat template's opening tokens stay cached)."""
    return f'Benchmark request {uuid4().hex[:12]}.\n' + system


# 執行一次測試呼叫並記錄各項耗時與速度。
async def measure(run, scenario, *, cache='miss', transport=None):
    key, label, purpose, message = scenario
    system, schema, max_tokens = prompts(purpose)
    if cache == 'miss':
        system = fresh_prompt(system)
    evidence, status = {}, 'OK'
    try:
        await llama.chat_json(system, message, schema, meta=evidence, max_tokens=max_tokens, transport=transport)
    except llama.LlamaError as error:
        status = error.reason_code
    memory = await llm_metrics.memory_snapshot(transport=transport) if status == 'OK' else {}
    model_bytes, vram = memory.get('model_bytes'), memory.get('vram_bytes')
    return {'run': run, 'scenario': key, 'label': label, 'cache_mode': cache, 'purpose': purpose, 'status': status,
            'occurred_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'model': evidence.get('server_model') or settings.llama_model, 'api_style': settings.llama_api_style,
            **{field: evidence.get(field) for field in llm_metrics.TIMING_FIELDS},
            'model_bytes': model_bytes, 'vram_bytes': vram, 'context_length': memory.get('context_length'),
            'ram_bytes': model_bytes - vram if model_bytes is not None and vram is not None else None}


# 基準測試：先做 cold 次冷啟動，再輪流跑各題 runs 次。
async def benchmark(runs, cold=0, *, cache='miss', transport=None, progress=None):
    """``cold`` cold starts (unload, then one call each), then ``runs`` rounds over the scenarios."""
    rows = []

    # 收集一筆結果（並回報進度）。
    async def add(row):
        rows.append(row)
        if progress:
            progress(row)
    for run in range(1, int(cold) + 1):
        await unload_model(transport=transport)
        await add(await measure(run, COLD, cache=cache, transport=transport))
    for run in range(1, runs + 1):
        for scenario in SCENARIOS:
            await add(await measure(run, scenario, cache=cache, transport=transport))
    return rows


# 寫出一份報告：逐次 CSV、摘要 CSV、三張 SVG 圖與 Markdown。
def write_report(out, prefix, rows, summary, memory, *, title, scope, info, group_key, include_api):
    out.mkdir(parents=True, exist_ok=True)
    raw_fields = BENCHMARK_FIELDS if group_key == 'scenario' else llm_metrics.RAW_FIELDS
    files = {
        f'{prefix}-raw.csv': llm_metrics.to_csv(rows, raw_fields),
        f'{prefix}-summary.csv': llm_metrics.to_csv(summary, llm_metrics.SUMMARY_FIELDS),
        f'{prefix}-latency.svg': perf_charts.latency_chart(summary),
        f'{prefix}-speed.svg': perf_charts.speed_chart(summary),
        f'{prefix}-memory.svg': perf_charts.memory_chart(memory, include_api=include_api,
                                                         note=llm_metrics.memory_note(memory)),
    }
    files[f'{prefix}-report.md'] = markdown(prefix, rows, summary, memory, title=title, scope=scope, info=info)
    for name, content in files.items():
        (out / name).write_text(content, encoding='utf-8')
    return [out / name for name in files]


# 報告中記憶體段落的說明文字。
def memory_intro(memory):
    capacity = memory.get('capacity') or {}
    parts = []
    if capacity.get('vram_mb') or capacity.get('ram_mb'):
        parts.append(f'模型主機容量（LLM_HOST_VRAM_MB／LLM_HOST_RAM_MB 設定值）：GPU VRAM {cell(capacity.get("vram_mb"))} MB、'
                     f'系統 RAM {cell(capacity.get("ram_mb"))} MB')
    else:
        parts.append('模型主機容量未設定（Ollama 不回報硬體容量，請設 LLM_HOST_VRAM_MB／LLM_HOST_RAM_MB 或 --host-vram-mb／--host-ram-mb）')
    if capacity.get('api_host_mb'):
        parts.append(f'API 主機 RAM {cell(capacity["api_host_mb"])} MB（/proc/meminfo）')
    return '每次推論成功後取樣一次 Ollama /api/ps。' + '；'.join(parts) + '。'


# 表格欄位格式（沒有值顯示 —）。
def cell(value, digits=0):
    if value is None or value == '':
        return '—'
    return perf_charts.number(value, digits) if isinstance(value, (int, float)) else str(value)


# 組出 Markdown 報告內容。
def markdown(prefix, rows, summary, memory, *, title, scope, info):
    ok = sum(1 for row in rows if row['status'] == 'OK')
    lines = [f'# {title}', '', scope, '',
             f'- 產生時間：{datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")}',
             f'- 模型：{info.get("model", settings.llama_model)}'
             + (f'（{info["parameter_size"]}，{info["quantization"]}）' if info.get('quantization') else '')
             + (f'，context {info["context_length"]}' if info.get('context_length') else ''),
             f'- 模型伺服器：{info.get("api_style", settings.llama_api_style)}'
             + (f' {info["server_version"]}' if info.get('server_version') else ''),
             f'- 量測端：Python {platform.python_version()}，{platform.system()} {platform.machine()}',
             f'- 呼叫次數：{len(rows)}（成功 {ok}、失敗 {len(rows) - ok}）', '',
             '## 每組摘要', '']
    # Prompt speed is listed only when every group processed full prompts (see the field notes).
    prompt_speed = bool(summary) and all(row.get('mean_prompt_tps') for row in summary)
    lines += ['| 組別 | 次數 | 成功 | 冷啟動 | 平均等待 ms | p50 ms | p95 ms | 載入 ms | 提示處理 ms | 生成 ms | '
              '提示 tokens | 快取命中 | 輸出 tokens | ' + ('提示 tok/s | ' if prompt_speed else '') + '生成 tok/s |',
              '|---' + '|---:' * (14 if prompt_speed else 13) + '|']
    for row in summary:
        hit = f'{row["cache_hit_pct"]:.0f}%' if row.get('cache_hit_pct') is not None else '—'
        lines.append(f'| {row["label"]} | {row["calls"]} | {row["ok"]} | {row["cold_starts"]} | '
                     f'{cell(row["mean_client_ms"])} | {cell(row["p50_client_ms"])} | {cell(row["p95_client_ms"])} | '
                     f'{cell(row["mean_load_ms"])} | {cell(row["mean_prompt_eval_ms"])} | {cell(row["mean_eval_ms"])} | '
                     f'{cell(row["mean_prompt_tokens"])} | {hit} | {cell(row["mean_output_tokens"])} | '
                     + (f'{cell(row["mean_prompt_tps"], 1)} | ' if prompt_speed else '')
                     + f'{cell(row["mean_output_tps"], 1)} |')
    lines += ['', '## 記憶體', '', memory_intro(memory), '',
              '| 項目 | 取樣次數 | 最小 MB | 平均 MB | 峰值 MB | 最大容量 MB | 峰值占容量 |',
              '|---|---:|---:|---:|---:|---:|---:|']
    capacity = memory.get('capacity') or {}
    for key, label, limit in (('model', '模型總佔用（/api/ps size）', None),
                              ('vram', '其中 GPU VRAM（size_vram）', capacity.get('vram_mb')),
                              ('ram', '其中系統 RAM（size − size_vram）', capacity.get('ram_mb')),
                              ('api_rss', 'API 程序常駐記憶體（VmRSS）', capacity.get('api_host_mb'))):
        stats = memory.get(key)
        if not stats:
            continue
        share = perf_charts.percent(stats['peak_mb'], limit) if limit else '—'
        # The model total spans VRAM and RAM, so it has no single limit.
        limit_text = '—' if key == 'model' else cell(limit, 0) if limit else '未設定'
        lines.append(f'| {label} | {stats["samples"]} | {cell(stats["min_mb"], 1)} | {cell(stats["mean_mb"], 1)} | '
                     f'{cell(stats["peak_mb"], 1)} | {limit_text} | {share} |')
    lines += ['', '## 長條圖', '',
              f'![平均耗時拆解]({prefix}-latency.svg)', '', f'![推論速度]({prefix}-speed.svg)', '',
              f'![記憶體用量]({prefix}-memory.svg)', '',
              '## 欄位說明', '',
              '- **平均等待 ms**：API 送出請求到收到完整回覆的時間（含網路與 JSON 解析），p50/p95 為中位數與第 95 百分位。',
              '- **載入 / 提示處理 / 生成**：Ollama 回報的 load_duration、prompt_eval_duration、eval_duration。'
              f'載入超過 {llm_metrics.COLD_LOAD_MS} ms 的呼叫計為冷啟動。其他 = 平均等待減去三個階段（網路、排程與 JSON）。',
              '- **快取命中**：prompt_eval_cached_count ÷ prompt_eval_count。系統提示詞相同時，Ollama 重用 KV 快取，只運算新的 token。',
              f'- **提示 tok/s**：完整處理提示詞（實際運算 ≥ {llm_metrics.PROMPT_TPS_MIN_TOKENS} 個 token）的呼叫，'
              '總運算 token ÷ 總 prompt_eval_duration。命中快取時只運算幾個新 token，固定開銷會讓速率失真，不列入；'
              '實際使用的紀錄若有組別每次都命中快取，表格不列此欄，速度圖第二張改畫快取命中率，完整處理速度請看基準測試'
              '（預設 --cache miss，每次都完整處理）。**生成 tok/s**：eval_count ÷ eval_duration 的平均。',
              '- **冷啟動**：模型不在記憶體、需從磁碟載入的呼叫另成一組，不計入其他組的平均。',
              '- **記憶體**：Ollama 只回報模型本身（權重與 KV 快取）的佔用，不含 Ollama 程序其他開銷；'
              'size_vram 等於 size 時模型完全在 GPU，系統 RAM 部分為 0。',
              f'- 原始資料：[{prefix}-raw.csv]({prefix}-raw.csv)；摘要：[{prefix}-summary.csv]({prefix}-summary.csv)。', '']
    return '\n'.join(lines)


# 基準測試範圍的說明文字。
def benchmark_scope(runs, cold, cache):
    return (f'以兩個 Agent 實際使用的系統提示詞與 JSON 結構，對 {len(SCENARIOS)} 個固定範例問題各跑 {runs} 次'
            '（輪流執行）' + (f'，另卸載模型後量測冷啟動 {cold} 次' if cold else '') + '。'
            + ('每次請求開頭加一行唯一編號，Ollama 無法沿用 KV 快取，每次都完整處理系統提示詞，'
               '因此每一組都量得到提示處理速度；耗時為未使用快取的情況，實際使用時多半命中快取、會更快。'
               '多出的這一行也可能改變模型的回答長度，各組輸出 token 數見下表。'
               if cache == 'miss' else '提示詞與 Agent 實際送出的相同，Ollama 會沿用 KV 快取。'))


# 執行 benchmark 子指令。
def run_benchmark(args):
    if not settings.llama_base_url:
        raise SystemExit('Set LLAMA_BASE_URL first. No model call was made.')

    # 印出每次執行的進度。
    def progress(row):
        print(f"{row['label']:<18} run {row['run']}: {row['status']} client {row.get('client_ms')} ms, "
              f"output {row.get('output_tps')} tok/s", file=sys.stderr)

    # 實際執行（非同步）。
    async def go():
        info = await server_info()
        rows = await benchmark(args.runs, args.cold, cache=args.cache, progress=progress)
        return info, rows
    info, rows = asyncio.run(go())
    labels = {row['scenario']: row['label'] for row in rows}
    summary = llm_metrics.summarize(rows, key='scenario', labels=labels)
    memory = llm_metrics.memory_overview(rows, vram_capacity_mb=args.host_vram_mb, ram_capacity_mb=args.host_ram_mb)
    scope = benchmark_scope(args.runs, args.cold, args.cache)
    return write_report(Path(args.out), BENCHMARK_PREFIX, rows, summary, memory, title='LLM 推論效能基準測試',
                        scope=scope, info=info, group_key='scenario', include_api=False)


# 執行 export 子指令：讀資料庫紀錄並輸出報告。
def run_export(args):
    from ..core.db import SessionLocal
    with SessionLocal() as db:
        rows = llm_metrics.recent_rows(db, days=args.days)
    if not rows:
        raise SystemExit(f'No agent calls were recorded in the last {args.days} days. '
                         'Use the assistants first, or check LLM_METRICS_ENABLED.')
    summary = llm_metrics.summarize(rows)
    memory = llm_metrics.memory_overview(rows, vram_capacity_mb=args.host_vram_mb, ram_capacity_mb=args.host_ram_mb)
    info = {'model': rows[-1]['model'], 'api_style': rows[-1]['api_style'],
            'context_length': next((row['context_length'] for row in reversed(rows) if row.get('context_length')), None)}
    scope = (f'學生實際使用選課助理時，Agent 呼叫本機模型的紀錄（最近 {args.days} 天，'
             f'{rows[0]["occurred_at"][:10]} 至 {rows[-1]["occurred_at"][:10]}）。不含學生訊息與身分。')
    return write_report(Path(args.out), EXPORT_PREFIX, rows, summary, memory, title='Agent LLM 推論效能統計',
                        scope=scope, info={k: v for k, v in info.items() if v}, group_key='purpose', include_api=True)


# 命令列參數：限定範圍的整數。
def bounded(low, high):
    """argparse type: an integer in [low, high] with a short error instead of listing every choice."""
    # 解析並檢查範圍。
    def parse(text):
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f'expected an integer from {low} to {high}') from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f'expected an integer from {low} to {high}')
        return value
    return parse


# 命令列入口：解析子指令並執行。
def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    default_out = str(Path(tempfile.gettempdir()) / 'llm-perf')
    bench = commands.add_parser('benchmark', help='Run fixed sample questions through both agents\' prompts.')
    bench.add_argument('--runs', type=bounded(1, 500), default=5, metavar='1-500',
                       help='Runs per sample question (default 5).')
    bench.add_argument('--cold', type=bounded(0, 200), nargs='?', const=1, default=0, metavar='0-200',
                       help='Cold starts to measure: unload the model before each (--cold alone means 1).')
    bench.add_argument('--cache', choices=('miss', 'reuse'), default='miss',
                       help='miss (default): process the whole prompt on every call; reuse: send the agents\' '
                            'prompts unchanged so Ollama reuses its KV cache.')
    bench.add_argument('--out', default=default_out, help=f'Output directory (default {default_out}).')
    export = commands.add_parser('export', help='Export the agents\' recorded calls from the database.')
    export.add_argument('--days', type=bounded(1, 365), default=30, metavar='1-365',
                        help='Days of records to include (default 30).')
    export.add_argument('--out', default=default_out, help=f'Output directory (default {default_out}).')
    for command in (bench, export):
        command.add_argument('--host-vram-mb', type=bounded(1, 16 * 1024 * 1024), default=None, metavar='MB',
                             help='GPU VRAM of the model host (default LLM_HOST_VRAM_MB; Ollama does not report it).')
        command.add_argument('--host-ram-mb', type=bounded(1, 16 * 1024 * 1024), default=None, metavar='MB',
                             help='System RAM of the model host (default LLM_HOST_RAM_MB).')
    args = parser.parse_args(argv)
    try:
        paths = run_benchmark(args) if args.command == 'benchmark' else run_export(args)
    except httpx.HTTPError as error:
        print(json.dumps({'status': 'failed', 'reason_code': 'LLAMA_UNREACHABLE',
                          'error_class': type(error).__name__}), file=sys.stderr)
        raise SystemExit(1) from None
    for path in paths:
        print(path.resolve())


if __name__ == '__main__':
    cli()
