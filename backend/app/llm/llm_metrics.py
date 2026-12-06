"""Performance statistics for the agents' local Llama inferences: latency, tokens/s, RAM and VRAM.

Every english_intent / chinese_intent (registration agent) and course_plan (query assistant) call records
one row in ``llm_inference_metrics``:

* the model server's own report (Ollama ``/api/chat``): load, prompt-evaluation and generation
  time, prompt / cached / output tokens and the derived tokens per second;
* ``client_ms``: how long this API process waited, network and JSON included;
* the model's memory from Ollama ``/api/ps`` right after the call: total size and the part in GPU
  VRAM (the remainder is in system RAM), plus the context length;
* this API process's resident memory (VmRSS), which includes Whisper when it is preloaded.

Student messages, answers and user identifiers are never stored. Recording is best effort: a
failure is logged and never changes the student's answer. ``LLM_METRICS_ENABLED=false`` turns
it off.
"""
# 【檔案用途】Agent 推論效能統計：每次呼叫 Llama 記錄耗時、token 數、tokens/s、RAM / VRAM（不記錄訊息內容）。
#   管理頁「LLM 推論效能」與 cli/llm_perf.py 報表都使用這裡的函式。

import asyncio
import csv
import io
import json
import logging
import math
import statistics
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from . import llama
from ..core.config import settings
from ..core.db import SessionLocal
from ..core.models import LlmInferenceMetric

log = logging.getLogger('courses.llm_metrics')

# Ollama reports a few tens of milliseconds of load time on every warm call; a model read from
# disk takes seconds. Calls above this threshold count as cold starts.
COLD_LOAD_MS = 500
COLD_GROUP, COLD_LABEL = 'cold_start', '冷啟動（含載入模型）'
# Prompt speed needs enough computed tokens to be a throughput figure (see summarize).
PROMPT_TPS_MIN_TOKENS = 64
MB = 1024 * 1024
PURPOSES = {'english_intent': '英文加退選意圖', 'chinese_intent': '中文加退選意圖', 'course_plan': '查詢計畫'}
TIMING_FIELDS = ('client_ms', 'total_ms', 'load_ms', 'prompt_eval_ms', 'eval_ms', 'prompt_tokens',
                 'cached_prompt_tokens', 'output_tokens', 'prompt_tps', 'output_tps')
MEMORY_FIELDS = ('model_bytes', 'vram_bytes', 'context_length', 'api_rss_bytes')
# Column ranges: INTEGER, NUMERIC(10,1) and BIGINT. An out-of-range value (a near-zero duration
# can give an absurd tokens/s) is left empty rather than failing the whole row.
COLUMN_LIMITS = {**{field: 2 ** 31 for field in TIMING_FIELDS}, 'prompt_tps': 10 ** 9, 'output_tps': 10 ** 9,
                 'model_bytes': 2 ** 63, 'vram_bytes': 2 ** 63, 'context_length': 2 ** 31, 'api_rss_bytes': 2 ** 63}
RAW_FIELDS = ('occurred_at', 'purpose', 'model', 'api_style', 'status', *TIMING_FIELDS, 'model_bytes',
              'vram_bytes', 'ram_bytes', 'context_length', 'api_rss_bytes')
SUMMARY_FIELDS = ('group', 'label', 'calls', 'ok', 'failed', 'cold_starts', 'mean_client_ms', 'p50_client_ms',
                  'p95_client_ms', 'mean_total_ms', 'mean_load_ms', 'mean_prompt_eval_ms', 'mean_eval_ms',
                  'mean_other_ms', 'mean_prompt_tokens', 'mean_cached_prompt_tokens', 'cache_hit_pct',
                  'mean_output_tokens', 'mean_prompt_tps', 'mean_output_tps', 'peak_model_mb', 'peak_vram_mb',
                  'peak_ram_mb', 'peak_api_rss_mb')


# 本程序目前使用的記憶體（Linux /proc）。
def process_rss_bytes():
    """Resident memory of this process (Linux /proc); None elsewhere."""
    try:
        for line in Path('/proc/self/status').read_text().splitlines():
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


# 從 Ollama /api/ps 的回應中取出模型的記憶體用量。
def model_memory(models, name=None):
    """The configured model's entry in Ollama's /api/ps answer, reduced to its memory figures."""
    name = name or settings.llama_model
    for row in models:
        if not isinstance(row, dict) or name not in (row.get('name'), row.get('model')):
            continue
        size, vram = row.get('size'), row.get('size_vram')
        if not isinstance(size, int) or size < 0:
            return {}
        vram = vram if isinstance(vram, int) and 0 <= vram <= size else None
        context = row.get('context_length')
        details = row.get('details') if isinstance(row.get('details'), dict) else {}
        return {'model_bytes': size, 'vram_bytes': vram,
                'context_length': context if isinstance(context, int) and context >= 0 else None,
                'parameter_size': details.get('parameter_size'), 'quantization': details.get('quantization_level')}
    return {}


# 目前模型的記憶體用量；不是 Ollama 或沒回應時回空字典。
async def memory_snapshot(*, transport=None):
    """The model's memory right now; {} when the server is not Ollama or does not answer."""
    try:
        return model_memory(await llama.loaded_models(transport=transport))
    except Exception:  # noqa: BLE001 - statistics must never break an answer (old server, test double)
        return {}


# 寫入一筆推論紀錄到 llm_inference_metrics 表。
def record(purpose, sample, status):
    row = LlmInferenceMetric(purpose=purpose, status=str(status)[:64], api_style=settings.llama_api_style,
                             model=str(sample.get('server_model') or settings.llama_model)[:255])
    for field in (*TIMING_FIELDS, *MEMORY_FIELDS):
        value = sample.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < COLUMN_LIMITS[field]:
            setattr(row, field, value)
    with SessionLocal.begin() as db:
        db.add(row)


# 記錄一次 Agent 呼叫（成功時才另外查詢記憶體用量）。
async def observe(purpose, evidence, status, *, transport=None):
    """Record one agent call. Only successful calls ask Ollama for memory: after a timeout or
    connection failure another request would only delay the error the student sees."""
    if not settings.llm_metrics_enabled:
        return
    sample = dict(evidence)
    if status == 'OK':
        sample.update(await memory_snapshot(transport=transport))
    sample['api_rss_bytes'] = process_rss_bytes()
    try:
        await asyncio.to_thread(record, purpose, sample, status)
    except Exception as error:  # noqa: BLE001
        log.warning(json.dumps({'llm_metrics': 'not_recorded', 'purpose': purpose,
                                'error_class': type(error).__name__}))


# Decimal 等型別轉成一般數字，方便輸出 JSON / CSV。
# ---- reading and summarising ------------------------------------------------------------
def plain(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


# 資料列轉成字典（另外算出系統 RAM 用量）。
def row_dict(row):
    data = {field: plain(getattr(row, field)) for field in RAW_FIELDS if field != 'ram_bytes'}
    data['ram_bytes'] = (row.model_bytes - row.vram_bytes
                         if row.model_bytes is not None and row.vram_bytes is not None else None)
    return data


# 查出最近 N 天的推論紀錄。
def recent_rows(db, days=7, limit=20000):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.scalars(select(LlmInferenceMetric).where(LlmInferenceMetric.occurred_at >= since)
                      .order_by(LlmInferenceMetric.occurred_at.desc()).limit(limit))
    return [row_dict(row) for row in rows][::-1]


# 計算百分位數（例如 p50、p95）。
def percentile(values, q):
    """Nearest-rank percentile (q in 0-100) of a non-empty list."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


# 是否為冷啟動（模型載入超過 500 ms）。
def is_cold(row):
    return row['status'] == 'OK' and (row.get('load_ms') or 0) >= COLD_LOAD_MS


# 伺服器實際計算的提示詞 token 數（扣掉 KV 快取重用的部分）。
def evaluated_tokens(row):
    """Prompt tokens the server actually computed (not reused from its KV cache)."""
    prompt = row.get('prompt_tokens')
    if not isinstance(prompt, (int, float)):
        return None
    cached = row.get('cached_prompt_tokens')
    return prompt - (cached if isinstance(cached, (int, float)) else 0)


# 依 Agent 分組統計：平均、p50、p95、各階段耗時、快取命中率、tokens/s。
def summarize(rows, key='purpose', labels=None, split_cold=True):
    """Aggregate rows per group. Timings and speeds use successful calls.

    Cold starts (the model loaded from disk) go to their own group so they do not inflate the
    warm averages; the group comes last. Prompt speed is total computed tokens / total
    prompt-evaluation time over calls that computed at least PROMPT_TPS_MIN_TOKENS: with a KV
    cache hit only a handful of new tokens run and fixed overhead would dominate the rate.
    """
    labels = {COLD_GROUP: COLD_LABEL, **(labels or PURPOSES)}
    groups = {}
    for row in rows:
        groups.setdefault(COLD_GROUP if split_cold and is_cold(row) else row[key], []).append(row)
    # Known groups in their label order (English agent first), others as seen, cold starts last.
    order = list(labels)
    groups = {name: groups[name] for name in sorted(
        groups, key=lambda name: (name == COLD_GROUP, order.index(name) if name in order else len(order)))}
    out = []
    for name, items in groups.items():
        ok = [row for row in items if row['status'] == 'OK']

        def values(field, rows=ok):
            return [row[field] for row in rows if isinstance(row.get(field), (int, float))]

        def mean(field):
            found = values(field)
            return round(statistics.fmean(found), 1) if found else None

        def peak_mb(field):
            found = values(field)
            return round(max(found) / MB, 1) if found else None

        client = values('client_ms')
        other = [max(0, row['client_ms'] - sum(row.get(f) or 0 for f in ('load_ms', 'prompt_eval_ms', 'eval_ms')))
                 for row in ok if isinstance(row.get('client_ms'), (int, float))]
        both = [row for row in ok if isinstance(row.get('prompt_tokens'), (int, float))
                and isinstance(row.get('cached_prompt_tokens'), (int, float))]
        prompt, cached = sum(row['prompt_tokens'] for row in both), sum(row['cached_prompt_tokens'] for row in both)
        full = [row for row in ok if (evaluated_tokens(row) or 0) >= PROMPT_TPS_MIN_TOKENS
                and (row.get('prompt_eval_ms') or 0) > 0]
        full_ms = sum(row['prompt_eval_ms'] for row in full)
        ram = [row['ram_bytes'] for row in ok if isinstance(row.get('ram_bytes'), (int, float))]
        out.append({
            'group': name, 'label': labels.get(name, name), 'calls': len(items), 'ok': len(ok),
            'failed': len(items) - len(ok), 'cold_starts': sum(1 for row in ok if is_cold(row)),
            'mean_client_ms': round(statistics.fmean(client), 1) if client else None,
            'p50_client_ms': percentile(client, 50) if client else None,
            'p95_client_ms': percentile(client, 95) if client else None,
            'mean_total_ms': mean('total_ms'), 'mean_load_ms': mean('load_ms'),
            'mean_prompt_eval_ms': mean('prompt_eval_ms'), 'mean_eval_ms': mean('eval_ms'),
            'mean_other_ms': round(statistics.fmean(other), 1) if other else None,
            'mean_prompt_tokens': mean('prompt_tokens'), 'mean_cached_prompt_tokens': mean('cached_prompt_tokens'),
            'cache_hit_pct': round(100 * cached / prompt, 1) if prompt else None,
            'mean_output_tokens': mean('output_tokens'),
            'mean_prompt_tps': round(sum(evaluated_tokens(row) for row in full) / (full_ms / 1000), 1) if full_ms else None,
            'mean_output_tps': mean('output_tps'), 'peak_model_mb': peak_mb('model_bytes'),
            'peak_vram_mb': peak_mb('vram_bytes'), 'peak_ram_mb': round(max(ram) / MB, 1) if ram else None,
            'peak_api_rss_mb': peak_mb('api_rss_bytes'),
        })
    return out


# 本機總記憶體（Linux /proc/meminfo）。
def host_ram_mb():
    """Total RAM of the machine running this process (Linux /proc/meminfo); None elsewhere."""
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemTotal:'):
                return round(int(line.split()[1]) / 1024, 1)
    except (OSError, ValueError, IndexError):
        pass
    return None


MEMORY_STATS = {'model': 'model_bytes', 'vram': 'vram_bytes', 'ram': 'ram_bytes', 'api_rss': 'api_rss_bytes'}


# 所有成功呼叫的記憶體取樣：次數、最小、平均、峰值。
def memory_overview(rows, *, vram_capacity_mb=None, ram_capacity_mb=None):
    """Memory samples across all successful calls (the same model serves both agents).

    Every successful call samples Ollama /api/ps once, so each figure has a sample count, a minimum,
    a mean and a peak. Capacities: the model host's GPU VRAM and system RAM come from
    LLM_HOST_VRAM_MB / LLM_HOST_RAM_MB (Ollama does not report hardware); the API host's RAM is
    read from /proc/meminfo.
    """
    ok = [row for row in rows if row['status'] == 'OK']
    out = {}
    for name, field in MEMORY_STATS.items():
        values = [row[field] for row in ok if isinstance(row.get(field), (int, float))]
        if values:
            out[name] = {'samples': len(values), 'min_mb': round(min(values) / MB, 1),
                         'mean_mb': round(statistics.fmean(values) / MB, 1), 'peak_mb': round(max(values) / MB, 1)}
    vram_capacity_mb = vram_capacity_mb if vram_capacity_mb is not None else settings.llm_host_vram_mb
    ram_capacity_mb = ram_capacity_mb if ram_capacity_mb is not None else settings.llm_host_ram_mb
    # Capacities are known without samples, so the admin page can show them for an empty period.
    out['capacity'] = {'vram_mb': vram_capacity_mb or None, 'ram_mb': ram_capacity_mb or None,
                       'api_host_mb': host_ram_mb() if 'api_rss' in out or not rows else None}
    for name in MEMORY_STATS:
        out[f'peak_{name}_mb'] = out[name]['peak_mb'] if name in out else None
    return out


# 模型放在 GPU VRAM 的比例（圖表副標題用）。
def memory_note(memory):
    """Share of the model held in GPU VRAM, for chart subtitles."""
    model, vram = memory.get('peak_model_mb'), memory.get('peak_vram_mb')
    if not model or vram is None:
        return ''
    return f'{100 * vram / model:.0f}% 在 GPU'


# CSV 單一欄位的格式化。
def csv_cell(value):
    if value is None:
        return ''
    # Text such as a model name reported by the server must not run as a spreadsheet formula.
    if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + value
    return value


# 紀錄轉成 CSV 文字。
def to_csv(rows, fields):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, extrasaction='ignore', lineterminator='\n')
    writer.writeheader()
    writer.writerows({field: csv_cell(row.get(field)) for field in fields} for row in rows)
    return buffer.getvalue()
