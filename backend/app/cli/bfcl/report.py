"""Score the BFCL-style evaluation and write score/ (CSV, SVG bar charts and a Markdown table).

Results are re-scored from the stored raw outputs and observations, so a change to the scoring
rules never needs another model run.

Tiers
* prompt      model, BFCL prompting mode (Appendix A prompt), AST matching
* structured  model, the agents' own prompt and JSON schema (FC-like), AST matching
* agent       the end-to-end agent with the real model: state-, response- and result-based checks
* oracle      the same agent with ground-truth model outputs: the ceiling set by guards and tools
"""
# 【檔案用途】BFCL 評分與報告：從保存的原始輸出重新評分，輸出 score/ 下的 CSV、SVG 長條圖與 Markdown 表格。

import csv
import io
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from ...llm import perf_charts
from .dataset import load
from .runner import compare_results, meets, score_prompt, structured_score

TIERS = ('prompt', 'structured', 'agent', 'oracle')
TIER_LABELS = {'prompt': '模型・提示模式', 'structured': '模型・結構化模式', 'agent': 'Agent 端到端', 'oracle': 'Agent＋理想模型'}
COLUMNS = [  # (column, label, group(s), category)
    ('st_simple', '單輪 Simple', ('single_turn',), 'simple'),
    ('st_multiple', '單輪 Multiple', ('single_turn',), 'multiple'),
    ('st_parallel', '單輪 Parallel', ('single_turn',), 'parallel'),
    ('st_parallel_multiple', '單輪 Parallel Multiple', ('single_turn',), 'parallel_multiple'),
    ('live_simple', 'Live Simple', ('live',), 'simple'),
    ('live_multiple', 'Live Multiple', ('live',), 'multiple'),
    ('live_parallel', 'Live Parallel', ('live',), 'parallel'),
    ('live_parallel_multiple', 'Live Parallel Multiple', ('live',), 'parallel_multiple'),
    ('irrelevance', 'Irrelevance', ('single_turn', 'live'), 'irrelevance'),
    ('relevance', 'Relevance', ('single_turn', 'live'), 'relevance'),
    ('mt_base', '多輪 Base', ('multi_turn',), 'base'),
    ('mt_missing_func', '多輪 Miss Func', ('multi_turn',), 'missing_func'),
    ('mt_missing_param', '多輪 Miss Param', ('multi_turn',), 'missing_param'),
    ('mt_long_context', '多輪 Long Context', ('multi_turn',), 'long_context'),
    ('agentic_sql', 'Agentic SQL', ('agentic',), 'sql'),
]
# BFCL Table 1, Llama-3.2-3B-Instruct (Prompt), for reference (general-purpose functions, not CourseFlow's).
PAPER_LLAMA_3B = {'st_simple': 73.8, 'st_multiple': 92.0, 'st_parallel': 80.5, 'st_parallel_multiple': 76.0,
                  'live_simple': 64.0, 'live_multiple': 64.9, 'live_parallel': 12.5, 'live_parallel_multiple': 45.8,
                  'irrelevance': 51.7, 'relevance': 88.9, 'mt_base': 8.5, 'mt_missing_func': 2.5,
                  'mt_missing_param': 4.5, 'mt_long_context': 5.5, 'agentic_sql': 5.0, 'overall': 35.6}


# 讀取某一層的所有結果。
def read_rows(out, tier):
    rows = {}
    for path in sorted((Path(out) / 'results' / tier).glob('*.jsonl')):
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                row = json.loads(line)
                rows[row['id']] = row
    return rows


# 用目前的評分規則重新評一題 Agent 端到端結果。
def rescore_agent(entry, row):
    flow = entry['courseflow']
    for name in ('oracle', 'real'):
        for turn, obs in zip(flow['turns'], row[name]):
            obs['valid'], obs['error_type'] = meets(turn['expect'], obs, obs.get('before', []), flow['route'])
    compare_results(entry, row['real'], row['oracle'])
    row['valid'] = all(turn['valid'] for turn in row['real'])
    row['oracle_valid'] = all(turn['valid'] for turn in row['oracle'])
    row['structured'] = structured_score(entry, row['real'])
    failed = next((turn for turn in row['real'] if not turn['valid']), None)
    row['error_type'] = failed['error_type'] if failed else None
    return row


# 收集所有題目、結果與評分。
def collect(out):
    data = load(out)
    entries = {entry['id']: entry for rows in data.values() for entry in rows}
    prompt = read_rows(out, 'prompt')
    for entry_id, row in prompt.items():
        if row.get('error_type') != 'api_error':
            row.update(score_prompt(entries[entry_id], row['output']))
    agent = {entry_id: rescore_agent(entries[entry_id], row) for entry_id, row in read_rows(out, 'agent').items()}
    verdicts = defaultdict(dict)  # tier -> id -> (valid or None, error_type)
    for entry_id, row in prompt.items():
        verdicts['prompt'][entry_id] = (row['valid'], row['error_type'])
    for entry_id, row in agent.items():
        verdicts['agent'][entry_id] = (row['valid'], row['error_type'])
        oracle_error = next((turn['error_type'] for turn in row['oracle'] if not turn['valid']), None)
        verdicts['oracle'][entry_id] = (row['oracle_valid'], oracle_error)
        if row['structured'] is not None:
            verdicts['structured'][entry_id] = (row['structured']['valid'], row['structured']['error_type'])
    return data, entries, prompt, agent, verdicts


# 計算正確率（%）與題數。
def accuracy(verdicts, ids):
    scored = [verdicts[entry_id][0] for entry_id in ids if entry_id in verdicts and verdicts[entry_id][0] is not None]
    return (round(100 * sum(scored) / len(scored), 1), len(scored)) if scored else (None, 0)


# 各層、各類別的正確率表。
def table(data, verdicts):
    """Tier -> column -> (accuracy, n). Overall is the mean of the tier's available columns."""
    result = {}
    for tier in TIERS:
        row = {}
        for column, _label, groups, category in COLUMNS:
            ids = [entry['id'] for group in groups for entry in data.get((group, category), [])]
            row[column] = accuracy(verdicts[tier], ids)
        scores = [value for value, n in row.values() if value is not None]
        row['overall'] = (round(statistics.fmean(scores), 1) if scores else None, len(scores))
        result[tier] = row
    return result


# 轉成 CSV 文字。
def to_csv(rows, fields):
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator='\n', extrasaction='ignore')
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


# 表格數字格式（沒有值顯示 —）。
def cell(value, digits=1):
    return '—' if value is None else f'{value:.{digits}f}'


# 統計耗時（平均、中位數、p95）。
def latency(prompt, agent):
    # 一組數值的統計量。
    def stats(values):
        values = [value for value in values if isinstance(value, (int, float))]
        if not values:
            return {}
        ordered = sorted(values)
        return {'n': len(values), 'mean_ms': round(statistics.fmean(values)),
                'p50_ms': ordered[len(ordered) // 2], 'p95_ms': ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]}
    model_turns = [turn['raw']['llm'] for row in agent.values() for turn in row['real'] if turn.get('raw')]
    return {
        'prompt': {**stats([row['llm'].get('client_ms') for row in prompt.values()]),
                   'mean_output_tokens': round(statistics.fmean([row['llm'].get('output_tokens', 0)
                                                                 for row in prompt.values()] or [0]), 1)},
        'structured': {**stats([llm.get('client_ms') for llm in model_turns]),
                       'mean_output_tokens': round(statistics.fmean([llm.get('output_tokens', 0)
                                                                     for llm in model_turns] or [0]), 1)},
        'agent': stats([turn['elapsed_ms'] for row in agent.values() for turn in row['real']]),
    }


# 寫出全部報告檔案。
def write(out):
    out = Path(out)
    data, entries, prompt, agent, verdicts = collect(out)
    scores = table(data, verdicts)
    score_dir = out / 'score'
    score_dir.mkdir(parents=True, exist_ok=True)
    files = {}

    # Table 1 style
    header = ['tier', 'label', 'overall', *[column for column, *_ in COLUMNS]]
    rows = [{'tier': tier, 'label': TIER_LABELS[tier], 'overall': cell(scores[tier]['overall'][0]),
             **{column: cell(scores[tier][column][0]) for column, *_ in COLUMNS}} for tier in TIERS]
    rows.append({'tier': 'paper_llama_3_2_3b_prompt', 'label': '論文 Llama-3.2-3B-Instruct (Prompt)',
                 'overall': PAPER_LLAMA_3B['overall'], **{column: PAPER_LLAMA_3B[column] for column, *_ in COLUMNS}})
    files['table.csv'] = to_csv(rows, header)

    # Per category detail with counts
    detail = []
    for (group, category), group_entries in sorted(data.items()):
        ids = [entry['id'] for entry in group_entries]
        for tier in TIERS:
            value, n = accuracy(verdicts[tier], ids)
            detail.append({'group': group, 'category': category, 'tier': tier, 'entries': len(ids), 'scored': n,
                           'correct': round(value * n / 100) if value is not None else '',
                           'accuracy': cell(value)})
    files['summary.csv'] = to_csv(detail, ['group', 'category', 'tier', 'entries', 'scored', 'correct', 'accuracy'])

    # Error distributions
    errors = []
    for tier in TIERS:
        counter = Counter(error for valid, error in verdicts[tier].values() if valid is False and error)
        errors += [{'tier': tier, 'error_type': error, 'count': count} for error, count in counter.most_common()]
    files['errors.csv'] = to_csv(errors, ['tier', 'error_type', 'count'])

    # Oracle (ceiling) vs real model, and who caused each failure
    breakdown = []
    for column, label, groups, category in COLUMNS:
        ids = [entry['id'] for group in groups for entry in data.get((group, category), []) if entry['id'] in agent]
        if not ids:
            continue
        model_errors = sum(1 for entry_id in ids if agent[entry_id]['oracle_valid'] and not agent[entry_id]['valid'])
        system_errors = sum(1 for entry_id in ids if not agent[entry_id]['oracle_valid'])
        breakdown.append({'column': column, 'label': label, 'entries': len(ids),
                          'oracle_accuracy': cell(accuracy(verdicts['oracle'], ids)[0]),
                          'agent_accuracy': cell(accuracy(verdicts['agent'], ids)[0]),
                          'model_caused_failures': model_errors, 'system_ceiling_failures': system_errors})
    files['agent_breakdown.csv'] = to_csv(breakdown, ['column', 'label', 'entries', 'oracle_accuracy', 'agent_accuracy',
                                                      'model_caused_failures', 'system_ceiling_failures'])

    # AST (structured output) vs execution agreement, BFCL Section 4.3
    pairs = [(row['structured']['valid'], row['valid']) for row in agent.values()
             if row.get('structured') and row['structured']['valid'] is not None]
    agreement = Counter((ast_ok, exec_ok) for ast_ok, exec_ok in pairs)
    files['agreement.csv'] = to_csv([{'ast_pass': ast_ok, 'exec_pass': exec_ok, 'count': count}
                                     for (ast_ok, exec_ok), count in sorted(agreement.items())],
                                    ['ast_pass', 'exec_pass', 'count'])
    by_column = []
    for column, label, groups, category in COLUMNS:
        ids = [entry['id'] for group in groups for entry in data.get((group, category), [])]
        ast_value, exec_value = accuracy(verdicts['structured'], ids)[0], accuracy(verdicts['agent'], ids)[0]
        if ast_value is not None and exec_value is not None:
            by_column.append((label, ast_value, exec_value))
    correlation = None
    if len(by_column) >= 3:
        try:
            correlation = round(statistics.correlation([x for _, x, _ in by_column], [y for *_, y in by_column]), 3)
        except statistics.StatisticsError:
            correlation = None

    timing = latency(prompt, agent)
    files['latency.csv'] = to_csv([{'tier': tier, **values} for tier, values in timing.items()],
                                  ['tier', 'n', 'mean_ms', 'p50_ms', 'p95_ms', 'mean_output_tokens'])

    # Charts
    chart_rows = [(label, [scores[tier][column][0] for tier in ('prompt', 'structured', 'agent')])
                  for column, label, *_ in COLUMNS]
    files['accuracy.svg'] = perf_charts.document(
        'BFCL 類別正確率', '三個評估層在各 BFCL 類別的正確率（%），— 表示該層不適用。',
        [lambda y: perf_charts.grouped_panel(chart_rows, ('模型・提示模式', '模型・結構化模式', 'Agent 端到端'),
                                             title='各類別正確率（%）', subtitle='同一批題目；— 表示該層不適用此類別',
                                             unit='%', digits=1, maximum=100, y0=y)])
    ceiling_rows = [(row['label'], [float(row['oracle_accuracy']) if row['oracle_accuracy'] != '—' else None,
                                    float(row['agent_accuracy']) if row['agent_accuracy'] != '—' else None])
                    for row in breakdown]
    files['agent_ceiling.svg'] = perf_charts.document(
        'Agent 正確率與理想模型上限', '同一 Agent 以理想模型（oracle）與真實模型執行的正確率（%）。',
        [lambda y: perf_charts.grouped_panel(ceiling_rows, ('Agent＋理想模型（上限）', 'Agent＋Llama 3.2 3B'),
                                             title='Agent 端到端正確率（%）',
                                             subtitle='理想模型＝每題直接給正確的結構化輸出；差距來自模型，未達 100% 的部分來自防護與工具',
                                             unit='%', digits=1, maximum=100, y0=y)])
    error_names = {'decode_error': '輸出無法解析', 'wrong_count': '呼叫數量錯誤', 'function_mismatch': '函式選錯',
                   'missing_required': '缺少參數', 'parameter_hallucination': '多出參數（幻覺）',
                   'type_mismatch': '參數型別錯誤', 'value_mismatch': '參數值錯誤', 'irrelevance_call': '不該呼叫卻呼叫',
                   'relevance_no_call': '該呼叫卻沒呼叫', 'api_error': '模型服務錯誤'}
    ast_errors = {tier: Counter(error for valid, error in verdicts[tier].values() if valid is False and error)
                  for tier in ('prompt', 'structured')}
    error_rows = [(error_names[name], [ast_errors['prompt'].get(name), ast_errors['structured'].get(name)])
                  for name in error_names if ast_errors['prompt'].get(name) or ast_errors['structured'].get(name)]
    files['ast_errors.svg'] = perf_charts.document(
        'AST 錯誤類型', '依 BFCL 圖 9 的檢查順序分類模型輸出錯誤（題數）。',
        [lambda y: perf_charts.grouped_panel(error_rows, ('模型・提示模式', '模型・結構化模式'),
                                             title='AST 錯誤類型（題數）', subtitle='依 BFCL 圖 9 的檢查順序取第一個錯誤',
                                             unit='題', y0=y)])
    agent_error_names = {'empty_turn_response': '該呼叫工具卻沒有', 'instance_state_mismatch': '課表狀態不符',
                         'execution_response_mismatch': '回應或結果不符', 'force_terminated': '逾時中止',
                         'api_error': '模型服務錯誤'}
    agent_counter = {group: Counter(row['error_type'] for row in agent.values()
                                    if row['group'] == group and not row['valid'] and row['error_type'])
                     for group in ('single_turn', 'live', 'multi_turn', 'agentic')}
    agent_error_rows = [(agent_error_names[name], [agent_counter[group].get(name) for group in
                                                   ('single_turn', 'live', 'multi_turn', 'agentic')])
                        for name in agent_error_names if any(agent_counter[group].get(name) for group in agent_counter)]
    files['agent_errors.svg'] = perf_charts.document(
        'Agent 錯誤類型', '依 BFCL 5.4.1 的確定性分類統計 Agent 端到端失敗（題數）。',
        [lambda y: perf_charts.grouped_panel(agent_error_rows, ('單輪', 'Live', '多輪', 'Agentic SQL'),
                                             title='Agent 端到端錯誤類型（題數）',
                                             subtitle='依 BFCL 5.4.1：取每題第一個失敗的回合', unit='題', y0=y)])

    # Markdown summary
    lines = ['# 評分摘要（自動產生）', '', '## 表 1 對照：各類別正確率（%）', '',
             '| 評估層 | 整體 | ' + ' | '.join(label for _, label, *_ in COLUMNS) + ' |',
             '|---|---:|' + '---:|' * len(COLUMNS)]
    for tier in TIERS:
        lines.append(f'| {TIER_LABELS[tier]} | {cell(scores[tier]["overall"][0])} | '
                     + ' | '.join(cell(scores[tier][column][0]) for column, *_ in COLUMNS) + ' |')
    lines.append('| 論文 Llama-3.2-3B-Instruct (Prompt)，通用函式 | 35.6 | '
                 + ' | '.join(str(PAPER_LLAMA_3B[column]) for column, *_ in COLUMNS) + ' |')
    lines += ['', '## 計分題數', '', '| 評估層 | ' + ' | '.join(label for _, label, *_ in COLUMNS) + ' |',
              '|---|' + '---:|' * len(COLUMNS)]
    for tier in TIERS:
        lines.append(f'| {TIER_LABELS[tier]} | ' + ' | '.join(str(scores[tier][column][1]) for column, *_ in COLUMNS) + ' |')
    lines += ['', '## Agent：理想模型上限與失敗來源', '',
              '| 類別 | 題數 | 理想模型 | 真實模型 | 模型造成的失敗 | 防護／工具上限造成的失敗 |', '|---|---:|---:|---:|---:|---:|']
    lines += [f'| {row["label"]} | {row["entries"]} | {row["oracle_accuracy"]} | {row["agent_accuracy"]} | '
              f'{row["model_caused_failures"]} | {row["system_ceiling_failures"]} |' for row in breakdown]
    total = sum(agreement.values())
    agree = agreement.get((True, True), 0) + agreement.get((False, False), 0)
    lines += ['', '## AST 與執行結果一致性（BFCL 4.3）', '',
              f'- 結構化輸出 AST 與 Agent 執行結果同為通過或同為失敗：{agree}/{total}'
              f'（{100 * agree / total:.1f}%）' if total else '- 無資料',
              f'- AST 通過、執行失敗：{agreement.get((True, False), 0)}；AST 失敗、執行通過：{agreement.get((False, True), 0)}',
              f'- 各類別 AST 正確率與執行正確率的 Pearson 相關係數：{correlation}' if correlation is not None else '',
              '', '## 延遲', '', '| 評估層 | 次數 | 平均 ms | p50 ms | p95 ms | 平均輸出 tokens |', '|---|---:|---:|---:|---:|---:|']
    for tier, values in timing.items():
        lines.append(f'| {tier} | {values.get("n", "—")} | {values.get("mean_ms", "—")} | {values.get("p50_ms", "—")} | '
                     f'{values.get("p95_ms", "—")} | {values.get("mean_output_tokens", "—")} |')
    files['report.md'] = '\n'.join(line for line in lines if line is not None) + '\n'
    files['scores.json'] = json.dumps({'table': {tier: {column: value for column, (value, _n) in row.items()}
                                                 for tier, row in scores.items()},
                                       'counts': {tier: {column: n for column, (_v, n) in row.items()}
                                                  for tier, row in scores.items()},
                                       'agreement': {f'{a}-{b}': count for (a, b), count in agreement.items()},
                                       'correlation': correlation, 'latency': timing}, ensure_ascii=False, indent=2)
    for name, content in files.items():
        (score_dir / name).write_text(content, encoding='utf-8')
    return [score_dir / name for name in files]
