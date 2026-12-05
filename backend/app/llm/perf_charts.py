"""Bar charts (SVG) for the LLM performance statistics, without plotting libraries.

Charts follow one style: horizontal bars at most 20 px thick, a 2 px surface gap between
stacked segments, a 4 px rounded data end and a square baseline end, hairline gridlines, one
value label per bar in the text ink (never the series colour), a legend only when there are
two or more series, and a <title> tooltip on every bar and segment. Measures with different
scales get separate panels instead of a second axis. The palette was checked with the dataviz
validator (lightness band, chroma, colour-blind separation); because the lighter hues are
below 3:1 against white, every value is also printed as text and in the CSV files.
"""
# 【檔案用途】不依賴繪圖套件，直接產生 SVG 長條圖：耗時、速度、記憶體三種圖。

from html import escape
import math

SURFACE, INK, INK_2, GRID, BASELINE = '#ffffff', '#191919', '#666666', '#e7e7e7', '#c2c2c2'
SERIES = ('#257de0', '#f47230', '#00b894', '#f2a600')
FONT = ("system-ui, -apple-system, 'Segoe UI', 'Noto Sans TC', 'Microsoft JhengHei', "
        "'PingFang TC', sans-serif")
WIDTH, ROW, BAR = 760, 36, 20
LATENCY_SERIES = ('模型載入', '提示處理', '生成輸出', '其他（網路、排程、JSON）')


# 估計文字寬度（中文字較寬），用於排版。
def text_width(text, size):
    return sum(size if ord(char) > 0x2E80 else size * (0.68 if char.isupper() or char.isdigit() else 0.56)
               for char in str(text))


# 數字加上千分位與指定小數位數。
def number(value, digits=0):
    return f'{value:,.{digits}f}'


# 數字加上單位。
def with_unit(value, unit):
    return f'{value}{unit}' if unit == '%' else f'{value} {unit}'


# 算出好讀的座標刻度（1、2、2.5、5 乘以 10 的次方）。
def nice_ticks(maximum, count=5):
    """Round axis ticks (1, 2, 2.5 or 5 times a power of ten) from 0 past ``maximum``."""
    if not maximum or maximum <= 0:
        return [0, 1]
    raw = maximum / count
    power = 10 ** math.floor(math.log10(raw))
    step = next(power * m for m in (1, 2, 2.5, 5, 10) if power * m >= raw)
    return [step * i for i in range(int(math.ceil(maximum / step - 1e-9)) + 1)]


# 一根長條的 SVG 路徑（資料端可圓角）。
def bar_path(x, y, width, height, rounded):
    """A bar from the baseline side (square) to the data end (4 px radius when ``rounded``)."""
    if width <= 0:
        return ''
    r = min(4, width, height / 2) if rounded else 0
    if not r:
        return f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height}"/>'
    right = x + width
    return (f'<path d="M{x:.1f},{y:.1f}H{right - r:.1f}A{r},{r} 0 0 1 {right:.1f},{y + r:.1f}'
            f'V{y + height - r:.1f}A{r},{r} 0 0 1 {right - r:.1f},{y + height:.1f}H{x:.1f}Z"/>')


# 一段 SVG 文字。
def text(x, y, value, *, size=12, fill=INK, anchor='start', weight=None):
    weight_attr = f' font-weight="{weight}"' if weight else ''
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"'
            f'{weight_attr}>{escape(str(value))}</text>')


# 一張長條圖（每列一根或多根長條）。
def panel(rows, series, *, title, subtitle, unit, digits=0, y0=0, legend=True, missing='未回報'):
    """One bar chart. ``rows`` is [(label, [value per series])]; returns (svg elements, height)."""
    out = [text(24, y0 + 28, title, size=16, weight=600), text(24, y0 + 48, subtitle, size=12, fill=INK_2)]
    top = y0 + 68
    if len(series) > 1 and legend:
        x = 24
        for index, name in enumerate(series):
            out.append(f'<rect x="{x}" y="{top - 4}" width="10" height="10" rx="2" fill="{SERIES[index]}"/>')
            out.append(text(x + 15, top + 5, name, size=12))
            x += 15 + text_width(name, 12) + 20
        top += 22
    reported = [any(isinstance(v, (int, float)) for v in values) for _label, values in rows]
    rows = [(label, [v if isinstance(v, (int, float)) and v > 0 else 0 for v in values]) for label, values in rows]
    if not rows or not any(sum(values) for _label, values in rows):
        out.append(text(24, top + 24, '尚無資料', size=13, fill=INK_2))
        return out, top + 48 - y0
    label_width = min(240, max(120, max(text_width(label, 13) for label, _values in rows) + 16))
    x0, x1 = 24 + label_width, WIDTH - 24 - 90
    ticks = nice_ticks(max(sum(values) for _label, values in rows))
    scale = (x1 - x0) / ticks[-1]
    height = len(rows) * ROW
    for tick in ticks[1:]:
        x = x0 + tick * scale
        out.append(f'<line x1="{x:.1f}" y1="{top - 4}" x2="{x:.1f}" y2="{top + height}" stroke="{GRID}" stroke-width="1"/>')
    for tick in ticks:
        label = number(tick, 0 if tick == int(tick) else 1)
        label = with_unit(label, unit) if tick == ticks[-1] else label
        out.append(text(x0 + tick * scale, top + height + 16, label, size=11, fill=INK_2, anchor='middle'))
    for index, (label, values) in enumerate(rows):
        y = top + index * ROW + (ROW - BAR) / 2
        total = sum(values)
        detail = ' · '.join(f'{name} {with_unit(number(value, digits), unit)}' for name, value in zip(series, values) if value)
        # Row-wide hit target (under the bars) so the tooltip appears anywhere on the row.
        out.append(f'<g><title>{escape(f"{label}：{detail}" if len(series) > 1 else f"{label}：{with_unit(number(total, digits), unit)}")}</title>'
                   f'<rect x="{x0}" y="{top + index * ROW}" width="{x1 - x0 + 90}" height="{ROW}" fill="{SURFACE}" fill-opacity="0"/></g>')
        out.append(text(x0 - 10, y + BAR / 2 + 4.5, label, size=13, anchor='end'))
        last = max(i for i, value in enumerate(values) if value) if total else -1
        x = x0
        for position, value in enumerate(values):
            if not value:
                continue
            width = value * scale
            drawn = width if position == last else max(0.0, width - 2)  # 2 px surface gap
            name = series[position]
            out.append(f'<g fill="{SERIES[position % len(SERIES)]}"><title>{escape(f"{label} · {name}：{with_unit(number(value, digits), unit)}")}</title>'
                       f'{bar_path(x, y, drawn, BAR, position == last)}</g>')
            x += width
        caption = with_unit(number(total, digits), unit) if reported[index] else missing
        out.append(text(x0 + total * scale + 6, y + BAR / 2 + 4.5, caption, size=12, fill=INK if reported[index] else INK_2))
    out.append(f'<line x1="{x0}" y1="{top - 4}" x2="{x0}" y2="{top + height}" stroke="{BASELINE}" stroke-width="1"/>')
    return out, top + height + 30 - y0


# 分組橫條圖：每列各系列一根長條，共用同一座標軸。
def grouped_panel(rows, series, *, title, subtitle, unit, digits=0, y0=0, maximum=None, missing='—'):
    """Grouped horizontal bars: one bar per series in each row, 2 px apart, on one shared axis.

    ``rows`` is [(label, [value or None per series])]; None prints ``missing`` instead of a bar.
    """
    out = [text(24, y0 + 28, title, size=16, weight=600), text(24, y0 + 48, subtitle, size=12, fill=INK_2)]
    top = y0 + 68
    x = 24
    for index, name in enumerate(series):
        out.append(f'<rect x="{x}" y="{top - 4}" width="10" height="10" rx="2" fill="{SERIES[index]}"/>')
        out.append(text(x + 15, top + 5, name, size=12))
        x += 15 + text_width(name, 12) + 20
    top += 22
    if not rows:
        out.append(text(24, top + 24, '尚無資料', size=13, fill=INK_2))
        return out, top + 48 - y0
    bar, gap, pad = 10, 2, 12
    row_height = len(series) * (bar + gap) - gap + pad
    label_width = min(240, max(120, max(text_width(label, 13) for label, _ in rows) + 16))
    x0, x1 = 24 + label_width, WIDTH - 24 - 70
    values = [value for _, items in rows for value in items if isinstance(value, (int, float))]
    ticks = nice_ticks(maximum or (max(values) if values else 1))
    scale = (x1 - x0) / ticks[-1]
    height = len(rows) * row_height
    for tick in ticks[1:]:
        gx = x0 + tick * scale
        out.append(f'<line x1="{gx:.1f}" y1="{top - 4}" x2="{gx:.1f}" y2="{top + height}" stroke="{GRID}" stroke-width="1"/>')
    for tick in ticks:
        label = number(tick, 0 if tick == int(tick) else 1)
        out.append(text(x0 + tick * scale, top + height + 16, with_unit(label, unit) if tick == ticks[-1] else label,
                        size=11, fill=INK_2, anchor='middle'))
    for index, (label, items) in enumerate(rows):
        y = top + index * row_height + pad / 2
        out.append(text(x0 - 10, y + (row_height - pad) / 2 + 4.5, label, size=13, anchor='end'))
        for position, value in enumerate(items):
            by = y + position * (bar + gap)
            name = series[position]
            if not isinstance(value, (int, float)):
                out.append(text(x0 + 6, by + bar - 1, missing, size=10, fill=INK_2))
                continue
            width = value * scale
            caption = with_unit(number(value, digits), unit)
            out.append(f'<g fill="{SERIES[position]}"><title>{escape(f"{label} · {name}：{caption}")}</title>'
                       f'{bar_path(x0, by, width, bar, True)}</g>')
            out.append(text(x0 + width + 4, by + bar - 1, caption, size=10, fill=INK_2))
    out.append(f'<line x1="{x0}" y1="{top - 4}" x2="{x0}" y2="{top + height}" stroke="{BASELINE}" stroke-width="1"/>')
    return out, top + height + 30 - y0


# 把多張圖組成一份完整的 SVG 檔案。
def document(title, description, panels):
    elements, y = [], 0
    for build in panels:
        part, height = build(y)
        elements += part
        y += height + 8
    height = y + 8
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" viewBox="0 0 {WIDTH} {height}" '
            f'role="img" aria-labelledby="chart-title chart-desc" font-family="{escape(FONT, quote=True)}">\n'
            f'<title id="chart-title">{escape(title)}</title><desc id="chart-desc">{escape(description)}</desc>\n'
            f'<rect width="{WIDTH}" height="{height}" fill="{SURFACE}"/>\n' + '\n'.join(elements) + '\n</svg>\n')


# 耗時圖：載入、提示處理、生成、其他四段堆疊。
def latency_chart(summary, *, note='Ollama 回報各階段；其他 = API 實際等待時間減去三個階段'):
    # 每組的四段平均耗時。
    def rows(items):
        return [(row['label'], [row.get('mean_load_ms'), row.get('mean_prompt_eval_ms'), row.get('mean_eval_ms'),
                                row.get('mean_other_ms')]) for row in items]
    warm = [row for row in summary if row['group'] != 'cold_start']
    cold = [row for row in summary if row['group'] == 'cold_start']
    panels = [lambda y: panel(rows(warm), LATENCY_SERIES, title='每次推論平均耗時（ms，模型已在記憶體）',
                              subtitle=note, unit='ms', y0=y)]
    if cold:
        # Seconds of model loading would flatten the warm bars, so cold starts get their own scale.
        panels.append(lambda y: panel(rows(cold), LATENCY_SERIES, title='冷啟動耗時（ms，模型從磁碟載入）',
                                      subtitle='比例尺與上圖不同；顏色同上圖圖例', unit='ms', y0=y, legend=False))
    return document('LLM 推論平均耗時拆解', '每組成功呼叫的平均耗時（毫秒），分成模型載入、提示處理、生成輸出與其他；'
                    '冷啟動另以獨立比例尺繪製。', panels)


# 速度圖：輸出 tokens/s（全部完整處理提示詞時另畫提示處理速度）。
def speed_chart(summary):
    """Output speed, then prompt speed when every group processed full prompts; otherwise the
    KV-cache hit rate (agents reuse the cached system prompt, leaving too few tokens to time)."""
    output = [(row['label'], [row.get('mean_output_tps')]) for row in summary]
    panels = [lambda y: panel(output, ('生成速度',), title='生成速度（output tokens/s）',
                              subtitle='eval_count ÷ eval_duration，越高越快', unit='tok/s', digits=1, y0=y)]
    if summary and all(row.get('mean_prompt_tps') for row in summary):
        prompt = [(row['label'], [row.get('mean_prompt_tps')]) for row in summary]
        panels.append(lambda y: panel(prompt, ('提示處理速度',), title='提示處理速度（prompt tokens/s）',
                                      subtitle='完整處理提示詞的呼叫：實際運算的提示 token ÷ prompt_eval_duration',
                                      unit='tok/s', digits=1, y0=y))
        description = '每組成功呼叫的平均生成速度與提示處理速度（tokens/s），兩者尺度不同，分開繪製。'
    else:
        hits = [(row['label'], [row.get('cache_hit_pct')]) for row in summary]
        panels.append(lambda y: panel(hits, ('快取命中率',), title='提示詞 KV 快取命中率（%）',
                                      subtitle='沿用快取的提示 token ÷ 全部提示 token；命中時只需處理新的問題文字',
                                      unit='%', y0=y))
        description = '每組成功呼叫的平均生成速度（tokens/s）與提示詞快取命中率（%），分開繪製。'
    return document('LLM 推論速度', description, panels)


TRACK = '#cce3fd'  # lighter step of the same blue ramp: a meter's unfilled capacity


# 用量占容量的百分比文字。
def percent(value, capacity):
    share = 100 * value / capacity
    return '<1%' if 0 < share < 1 else f'{share:.0f}%'


# 取樣次數與最小 / 峰值的說明文字。
def sample_text(stats):
    if stats['min_mb'] == stats['peak_mb']:
        return f'{stats["samples"]} 次取樣皆為 {number(stats["peak_mb"])} MB'
    return (f'{stats["samples"]} 次取樣：最小 {number(stats["min_mb"])} · 平均 {number(stats["mean_mb"])} · '
            f'峰值 {number(stats["peak_mb"])} MB')


# 容量條：底條是容量，填色是峰值用量。
def meter_list(rows, *, title, subtitles, y0=0):
    """A meter per row: the track is the row's capacity, the fill its peak use, the figure beside it.

    ``rows`` is [(label, stats, capacity_mb, capacity_name, missing_hint)]; rows without a capacity
    print the amount and how to set the capacity instead of a bar.
    """
    out = [text(24, y0 + 28, title, size=16, weight=600)]
    wrapped = []
    for line in subtitles:  # break long subtitles at a full-width semicolon
        while text_width(line, 12) > WIDTH - 48 and '；' in line:
            head, line = line.split('；', 1)
            wrapped.append(head + '；')
        wrapped.append(line)
    subtitles = wrapped
    for index, line in enumerate(subtitles):
        out.append(text(24, y0 + 48 + index * 18, line, size=12, fill=INK_2))
    top = y0 + 48 + len(subtitles) * 18 + 6
    rows = [row for row in rows if row[1]]
    if not rows:
        out.append(text(24, top + 24, '尚無資料', size=13, fill=INK_2))
        return out, top + 48 - y0
    # Legend: the two states of one series.
    out.append(f'<rect x="24" y="{top}" width="10" height="10" rx="2" fill="{SERIES[0]}"/>')
    out.append(text(39, top + 9, '使用量（峰值）', size=12))
    x = 39 + text_width('使用量（峰值）', 12) + 20
    out.append(f'<rect x="{x:.1f}" y="{top}" width="10" height="10" rx="2" fill="{TRACK}"/>')
    out.append(text(x + 15, top + 9, '最大容量', size=12))
    top += 28
    label_width = min(220, max(120, max(text_width(row[0], 13) for row in rows) + 16))
    x0, x1 = 24 + label_width, WIDTH - 24 - 180
    pitch, bar = 54, 16
    height = len(rows) * pitch
    if any(row[2] for row in rows):
        for share in (25, 50, 75, 100):
            gx = x0 + (x1 - x0) * share / 100
            out.append(f'<line x1="{gx:.1f}" y1="{top - 4}" x2="{gx:.1f}" y2="{top + height - 14}" stroke="{GRID}" stroke-width="1"/>')
        for share in (0, 25, 50, 75, 100):
            out.append(text(x0 + (x1 - x0) * share / 100, top + height + 2, f'{share}%', size=11, fill=INK_2, anchor='middle'))
    for index, (label, stats, capacity, capacity_name, missing) in enumerate(rows):
        y = top + index * pitch
        peak = stats['peak_mb']
        out.append(text(x0 - 12, y + bar / 2 + 4.5, label, size=13, anchor='end'))
        if capacity:
            detail = (f'{label}：峰值 {number(peak)} MB / {capacity_name} {number(capacity)} MB'
                      f'（{percent(peak, capacity)}）；{sample_text(stats)}')
            width = (x1 - x0) * min(peak / capacity, 1)
            out.append(f'<g><title>{escape(detail)}</title>'
                       f'<g fill="{TRACK}">{bar_path(x0, y, x1 - x0, bar, True)}</g>'
                       f'<g fill="{SERIES[0]}">{bar_path(x0, y, width, bar, True)}</g></g>')
            out.append(text(x1 + 10, y + bar / 2 + 4.5,
                            f'{number(peak)} / {number(capacity)} MB · {percent(peak, capacity)}', size=12))
        else:
            out.append(f'<g><title>{escape(f"{label}：峰值 {number(peak)} MB；{sample_text(stats)}")}</title>'
                       + text(x0, y + bar / 2 + 4.5, f'{number(peak)} MB（{missing}）', size=12) + '</g>')
        out.append(text(x0, y + bar + 15, sample_text(stats), size=11, fill=INK_2))
    if any(row[2] for row in rows):
        out.append(f'<line x1="{x0}" y1="{top - 4}" x2="{x0}" y2="{top + height - 14}" stroke="{BASELINE}" stroke-width="1"/>')
    return out, top + height + 16 - y0


# 記憶體圖：模型主機的 GPU VRAM、系統 RAM，以及 API 主機的 RAM 峰值。
def memory_chart(memory, *, include_api=True, note=''):
    """Peak memory against each limit: the model host's GPU VRAM and system RAM, and the API host's RAM."""
    capacity = memory.get('capacity') or {}
    model = memory.get('model')
    subtitles = []
    if model:
        subtitles.append(f'每次推論成功後取樣 Ollama /api/ps，共 {model["samples"]} 次；模型總佔用（權重與 KV 快取）峰值 '
                         f'{number(model["peak_mb"])} MB' + (f'，{note}' if note else ''))
    host = (f'模型主機 GPU VRAM {number(capacity["vram_mb"])} MB、系統 RAM {number(capacity["ram_mb"])} MB（設定值）'
            if capacity.get('vram_mb') and capacity.get('ram_mb') else '模型主機未設定（LLM_HOST_VRAM_MB／LLM_HOST_RAM_MB）')
    subtitles.append(f'最大容量：{host}' + ('；API 主機 RAM 讀自 /proc/meminfo' if include_api else ''))
    rows = [('GPU VRAM', memory.get('vram'), capacity.get('vram_mb'), 'VRAM 容量', '未設定 LLM_HOST_VRAM_MB'),
            ('系統 RAM（模型部分）', memory.get('ram'), capacity.get('ram_mb'), 'RAM 容量', '未設定 LLM_HOST_RAM_MB')]
    if include_api:
        rows.append(('API 程序 RSS', memory.get('api_rss'), capacity.get('api_host_mb'), 'API 主機 RAM', '無法讀取主機容量'))
    return document('LLM 記憶體用量與容量', '模型在 GPU VRAM 與系統 RAM 的峰值用量、API 程序常駐記憶體，各自對照最大容量，並列出取樣次數與最小、平均、峰值。',
                    [lambda y: meter_list(rows, title='記憶體用量與最大容量（MB）', subtitles=subtitles, y0=y)])
