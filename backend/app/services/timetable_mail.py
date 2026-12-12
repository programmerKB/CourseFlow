"""Weekly timetable in emails, shared by the timetable notice and registration confirmations."""
# 【檔案用途】信件裡的課表：純文字課程清單，以及和網頁「我的課表」相同樣式的 HTML 週課表。
# 【呼叫者】worker.py（「寄送課表」的信）、services/gmail.py（選課確認信附上目前課表）。
#   信件軟體不支援 CSS grid 與外部樣式，所以 HTML 全部用表格與行內樣式；純文字版本留給不顯示 HTML 的信箱。

import html

WEEKDAYS = '一二三四五六日'
# 課表信的顏色與網頁「我的課表」一致：正式選課紫色、初選待分發黃色。
CARD_STYLES = {
    'ENROLLED': 'background:#edeafb;border-left:3px solid #8c80d8;color:#65538f;',
    'PENDING': 'background:#fff3d8;border-left:3px solid #bd8a32;color:#805715;',
}
# 本次加選（或錄取）的課在課表上的標記。
BADGE = ('display:inline-block;white-space:nowrap;background:#514bd5;color:#ffffff;border-radius:4px;'
         'padding:1px 6px;font-size:11px;font-weight:bold;')
FONT = "'Noto Sans TC','Microsoft JhengHei','PingFang TC',Arial,sans-serif"


def esc(value):
    return html.escape(str(value))


# 班別的識別（信件快照沒有班別 ID）：課號＋班別。
def section_key(section):
    return section['code'], section['section_no']


# 把課表排成信件內文的文字行。highlight 中的班別加上「（mark）」；hide_empty_pending 時沒有待分發就不列這一段。
def timetable_lines(timetable, *, highlight=(), mark='', hide_empty_pending=False):
    lines = ['上課時間以臺北時間顯示。']
    groups = (
        (f'正式選課（{timetable["total_credits"]} 學分，上限 {timetable["credit_limit"]} 學分）', timetable['items']),
        ('初選待分發', timetable['pending_items']),
    )
    for heading, sections in groups:
        if hide_empty_pending and heading == '初選待分發' and not sections:
            continue
        lines.extend(('', heading))
        if not sections:
            lines.append('目前沒有課程。')
        for section in sections:
            suffix = f'（{mark}）' if mark and section_key(section) in highlight else ''
            lines.append(f'• {section["code"]} {section["title"]}（{section["section_no"]} 班，{section["credits"]} 學分）'
                         + suffix)
            if not section['meetings']:
                lines.append('  上課時間尚未安排。')
            for meeting in section['meetings']:
                day = WEEKDAYS[meeting['weekday'] - 1]
                start, end = meeting['start_time'][:5], meeting['end_time'][:5]
                lines.append(f'  週{day} {start}–{end} {meeting["room"]}')
    return lines


# HTML 週課表（星期一到星期日七欄，同一天依開始時間排序）＋圖例＋下方的課程清單。
def week_grid_html(timetable, *, highlight=(), mark=''):
    rows = [(section, 'ENROLLED') for section in timetable['items']] + \
           [(section, 'PENDING') for section in timetable['pending_items']]
    badge = lambda section, prefix: (f'{prefix}<span style="{BADGE}">{esc(mark)}</span>'
                                     if mark and section_key(section) in highlight else '')
    days = []
    for weekday in range(1, 8):
        blocks = sorted(((meeting, section, status) for section, status in rows
                         for meeting in section['meetings'] if meeting['weekday'] == weekday),
                        key=lambda block: block[0]['start_time'])
        cards = ''.join(
            f'<div style="{CARD_STYLES[status]}border-radius:6px;padding:8px 7px;margin:0 0 8px;text-align:left;">'
            f'<div style="font-size:12px;">{esc(meeting["start_time"][:5])}–{esc(meeting["end_time"][:5])}</div>'
            f'<div style="font-size:13px;font-weight:bold;margin:5px 0;">{esc(section["title"])}{badge(section, "<br>")}</div>'
            f'<div style="font-size:12px;">{esc(" · ".join(filter(None, (meeting["room"], "待分發" if status == "PENDING" else ""))))}'
            '</div></div>'
            for meeting, section, status in blocks)
        days.append(
            '<td valign="top" style="width:14.28%;background:#f6f8fc;border-radius:8px;padding:8px 6px;">'
            f'<div style="font-size:13px;color:#6a7990;text-align:center;padding:4px 0 10px;'
            f'border-bottom:1px solid #e3e8f0;margin-bottom:10px;">星期{WEEKDAYS[weekday - 1]}</div>'
            + (cards or '<div style="font-size:12px;color:#8995a8;text-align:center;padding:8px 0;">尚無課程</div>')
            + '</td>')
    cell = 'padding:8px 10px;border-bottom:1px solid #e1e7ef;font-size:13px;'
    listing = ''.join(
        f'<tr><td style="{cell}">{esc(section["code"])} {esc(section["title"])}{badge(section, " ")}</td>'
        f'<td style="{cell}">{esc(section["section_no"])} 班</td><td style="{cell}">{esc(section["credits"])} 學分</td>'
        f'<td style="{cell}">{"正式選課" if status == "ENROLLED" else "初選待分發"}'
        f'{"" if section["meetings"] else "（上課時間尚未安排）"}</td></tr>'
        for section, status in rows) or f'<tr><td colspan="4" style="{cell}color:#8995a8;">目前沒有課程。</td></tr>'
    legend = ''.join(f'<span style="{CARD_STYLES[status]}border-radius:4px;padding:2px 8px;margin-right:8px;'
                     f'font-size:12px;">{label}</span>'
                     for status, label in (('ENROLLED', '正式選課'), ('PENDING', '初選待分發')))
    if mark and highlight:
        legend += f'<span style="{BADGE}">{esc(mark)}</span>'
    return (
        f'<p style="margin:0 0 12px;">{legend}</p>'
        '<table role="presentation" width="100%" cellspacing="6" cellpadding="0" '
        'style="border-collapse:separate;table-layout:fixed;min-width:640px;"><tr>' + ''.join(days) + '</tr></table>'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="border-collapse:collapse;margin-top:16px;">'
        f'<tr><th align="left" style="{cell}color:#61728a;">課程</th><th align="left" style="{cell}color:#61728a;">班別</th>'
        f'<th align="left" style="{cell}color:#61728a;">學分</th><th align="left" style="{cell}color:#61728a;">狀態</th></tr>'
        f'{listing}</table>')


# 完整的 HTML 信件：內容（已逸出的 HTML）、「查看我的課表」連結與寄件說明。
def html_document(body, link, link_label='查看我的課表'):
    return (
        '<!DOCTYPE html><html lang="zh-Hant"><body style="margin:0;padding:16px;background:#ffffff;color:#18283f;'
        f'font-family:{FONT};">{body}'
        f'<p style="font-size:13px;margin:18px 0 6px;"><a href="{esc(link)}" style="color:#514bd5;">{esc(link_label)}</a></p>'
        '<p style="font-size:12px;color:#8995a8;margin:0;">此信由 CourseFlow 選課系統寄出。</p></body></html>')


# 「寄送課表」的信：純文字內容。
def timetable_email_lines(payload):
    return timetable_lines(payload)


# 「寄送課表」的信：HTML 週課表。
def timetable_email_html(payload, link):
    return html_document(
        f'<h2 style="font-size:18px;margin:0 0 4px;">{esc(payload.get("term_code", ""))} 每週課表</h2>'
        f'<p style="font-size:13px;color:#61728a;margin:0 0 10px;">上課時間以臺北時間顯示 · 正式選課 '
        f'{esc(payload["total_credits"])} 學分，上限 {esc(payload["credit_limit"])} 學分</p>'
        + week_grid_html(payload), link)
