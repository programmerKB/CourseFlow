"""Transactional outbox: leases committed before delivery, token guarded completion.

Every email (registration confirmations, timetables, allocation results and
login alerts) uses one transport chosen by GMAIL_TRANSPORT:

* ``api`` (default): the Gmail API (``users.messages.send``), as the teacher specification requires.
* ``smtp``: Gmail SMTP with an app password (smtp.gmail.com:587, STARTTLS), or the bundled Mailpit
  inbox when SMTP_HOST=mailpit and no account is set.
"""
# 【檔案用途】寄信背景程式（Outbox Worker）。
# 【對應老師需求】T-03 選課成功後以 Gmail API 寄確認信。
# 【運作方式】選課交易只「寫一筆待寄信」到 notification_outbox 表；本程式另外一個容器不斷取出待寄的信寄出。
#   好處：寄信失敗不會讓選課失敗，也不會重複寄；失敗會依 1 分鐘、5 分鐘重試，最多 3 次。
# 【執行方式】python -m app.worker（Docker 的 worker 容器）

import argparse
import html
import json
import logging
import signal
import smtplib
import ssl
import threading
from contextlib import closing
from datetime import timedelta
from email.message import EmailMessage
from email.utils import make_msgid
from urllib.parse import urlencode
from uuid import uuid4
from sqlalchemy import select, update, or_, and_
from .core.db import SessionLocal
from .core.config import settings
from .services.gmail import GMAIL_HINTS, GmailError, build_confirmation, sender, send_message
from .services.login_alert import LOGIN_ALERT_TYPE, build_login_alert
from .services.mailbox import recipient
from .core.models import NotificationOutbox, User
from .services.registration import CONFIRMATION_TYPE, now

log = logging.getLogger('courses.worker')

SMTP_HINTS = {
    'SMTP_NOT_CONFIGURED': 'SMTP_HOST 是 smtp.gmail.com，但 SMTP_USER 或 SMTP_PASSWORD 未填。填入 Gmail 地址與 16 碼'
                           '應用程式密碼後重建 api 與 worker，再執行 manage retry-failed 重寄。',
    'SMTP_AUTH_FAILED': 'Gmail 拒絕登入：SMTP_USER 須是完整 Gmail 地址，SMTP_PASSWORD 須是 16 碼「應用程式密碼」'
                        '（帳戶要先開啟兩步驟驗證），不是 Gmail 登入密碼。修正後執行 manage retry-failed 重寄。',
    'SMTP_AUTH_TLS_REQUIRED': 'SMTP 登入需要 TLS。請啟用 SMTP_STARTTLS 或使用 SMTP_PORT=465。'
                              'Mailpit 預覽請清空 SMTP_USER 與 SMTP_PASSWORD。',
    'SMTP_UNREACHABLE': '連不到 SMTP 伺服器：核對 SMTP_HOST、SMTP_PORT（Gmail 為 smtp.gmail.com、587）與主機對外網路。',
    'SMTP_STARTTLS_UNSUPPORTED': '伺服器不支援 STARTTLS；請核對 SMTP_HOST、SMTP_PORT 與 SMTP_STARTTLS。Gmail 使用 smtp.gmail.com:587 並開啟 STARTTLS。',
    'SMTP_AUTH_UNSUPPORTED': '伺服器不支援帳密登入；若目前連到 Mailpit，寄送真實郵件需改成 smtp.gmail.com。Mailpit 預覽請清空 SMTP_USER 與 SMTP_PASSWORD。',
}


# SMTP 設定或登入錯誤：只保存固定的錯誤代碼，不保存郵件伺服器回傳的原文（可能含個資）。
class SMTPConfigurationError(smtplib.SMTPNotSupportedError):
    """Only predefined codes/hints are stored; provider responses may contain private data."""
    # 記錄錯誤代碼與是否為「永久錯誤」（永久錯誤不重試）。
    def __init__(self, code, *, permanent=True):
        self.code = code
        self.permanent = permanent
        super().__init__(SMTP_HINTS[code])


RECIPIENT_HINTS = {
    'RECIPIENT_UNDELIVERABLE': '收件信箱是 @example.test 這類測試網域，也沒有可用的展示信箱（DEMO_INBOX 或寄件人），'
                               '寄出只會退信，所以沒有寄出。設定寄件人或 DEMO_INBOX，或用 manage set-email 改信箱後，'
                               '執行 manage retry-failed --error RECIPIENT_UNDELIVERABLE 重寄。',
}


# 收件信箱無效：不寄出，直接記為永久失敗（不重試）。
class RecipientError(Exception):
    permanent = True

    def __init__(self, code):
        self.code = code
        super().__init__(RECIPIENT_HINTS[code])


# 例外轉成要存進資料庫的錯誤代碼。
def error_code(error):
    return error.code if isinstance(error, (SMTPConfigurationError, GmailError, RecipientError)) else type(error).__name__


# 讀取 Gmail 應用程式密碼（去掉複製時夾帶的空白）。
def smtp_password():
    # Google shows app passwords in four groups ("abcd efgh ijkl mnop"); the spaces are not part of it.
    return settings.smtp_password.get_secret_value().replace(' ', '').strip()


# 取出一封待寄的信並「租用」60 秒（FOR UPDATE SKIP LOCKED：多個 Worker 也不會搶到同一封）。
def claim_one():
    with SessionLocal.begin() as db:
        at = now(db)
        row = db.scalar(select(NotificationOutbox).where(or_(
            and_(NotificationOutbox.status == 'PENDING', NotificationOutbox.next_attempt_at <= at),
            and_(NotificationOutbox.status == 'PROCESSING', NotificationOutbox.lease_until <= at)))
            .order_by(NotificationOutbox.next_attempt_at, NotificationOutbox.id).with_for_update(skip_locked=True).limit(1))
        if row is None:
            return None
        if row.attempt_count >= 3:
            row.status, row.claim_token, row.lease_until, row.last_error = 'FAILED', None, None, 'LEASE_EXPIRED'
            return {'terminal': True}
        row.status, row.attempt_count = 'PROCESSING', row.attempt_count + 1
        row.claim_token, row.lease_until = str(uuid4()), at + timedelta(seconds=60)
        user = db.get(User, row.recipient_user_id)
        return {'id': row.id, 'claim_token': row.claim_token, 'attempt_count': row.attempt_count, 'term_id': row.term_id,
                'email': user.email, 'type': row.type, 'payload': row.payload}


# 把課表內容排成信件內文的文字行。
def timetable_email_lines(payload):
    lines = ['上課時間以臺北時間顯示。']
    groups = (
        (f'正式選課（{payload["total_credits"]} 學分，上限 {payload["credit_limit"]} 學分）', payload['items']),
        ('初選待分發', payload['pending_items']),
    )
    for heading, sections in groups:
        lines.extend(('', heading))
        if not sections:
            lines.append('目前沒有課程。')
        for section in sections:
            lines.append(f'• {section["code"]} {section["title"]}（{section["section_no"]} 班，{section["credits"]} 學分）')
            if not section['meetings']:
                lines.append('  上課時間尚未安排。')
            for meeting in section['meetings']:
                day = '一二三四五六日'[meeting['weekday'] - 1]
                start, end = meeting['start_time'][:5], meeting['end_time'][:5]
                lines.append(f'  週{day} {start}–{end} {meeting["room"]}')
    return lines


WEEKDAYS = '一二三四五六日'
# 課表信的顏色與網頁「我的課表」一致：正式選課紫色、初選待分發黃色。
CARD_STYLES = {
    'ENROLLED': 'background:#edeafb;border-left:3px solid #8c80d8;color:#65538f;',
    'PENDING': 'background:#fff3d8;border-left:3px solid #bd8a32;color:#805715;',
}


# 把課表排成 HTML 週課表（星期一到星期日七欄，同一天依開始時間排序），下方附課程清單。
# 信件軟體不支援 CSS grid 與外部樣式，所以全部用表格與行內樣式；純文字版本仍保留給不顯示 HTML 的信箱。
def timetable_email_html(payload, link):
    esc = lambda value: html.escape(str(value))
    rows = [(section, 'ENROLLED') for section in payload['items']] + \
           [(section, 'PENDING') for section in payload['pending_items']]
    days = []
    for weekday in range(1, 8):
        blocks = sorted(((meeting, section, status) for section, status in rows
                         for meeting in section['meetings'] if meeting['weekday'] == weekday),
                        key=lambda block: block[0]['start_time'])
        cards = ''.join(
            f'<div style="{CARD_STYLES[status]}border-radius:6px;padding:8px 7px;margin:0 0 8px;text-align:left;">'
            f'<div style="font-size:12px;">{esc(meeting["start_time"][:5])}–{esc(meeting["end_time"][:5])}</div>'
            f'<div style="font-size:13px;font-weight:bold;margin:5px 0;">{esc(section["title"])}</div>'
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
        f'<tr><td style="{cell}">{esc(section["code"])} {esc(section["title"])}</td>'
        f'<td style="{cell}">{esc(section["section_no"])} 班</td><td style="{cell}">{esc(section["credits"])} 學分</td>'
        f'<td style="{cell}">{"正式選課" if status == "ENROLLED" else "初選待分發"}'
        f'{"" if section["meetings"] else "（上課時間尚未安排）"}</td></tr>'
        for section, status in rows) or f'<tr><td colspan="4" style="{cell}color:#8995a8;">目前沒有課程。</td></tr>'
    legend = ''.join(f'<span style="{CARD_STYLES[status]}border-radius:4px;padding:2px 8px;margin-right:8px;'
                     f'font-size:12px;">{label}</span>'
                     for status, label in (('ENROLLED', '正式選課'), ('PENDING', '初選待分發')))
    return (
        '<!DOCTYPE html><html lang="zh-Hant"><body style="margin:0;padding:16px;background:#ffffff;color:#18283f;'
        'font-family:\'Noto Sans TC\',\'Microsoft JhengHei\',\'PingFang TC\',Arial,sans-serif;">'
        f'<h2 style="font-size:18px;margin:0 0 4px;">{esc(payload.get("term_code", ""))} 每週課表</h2>'
        f'<p style="font-size:13px;color:#61728a;margin:0 0 10px;">上課時間以臺北時間顯示 · 正式選課 '
        f'{esc(payload["total_credits"])} 學分，上限 {esc(payload["credit_limit"])} 學分</p>'
        f'<p style="margin:0 0 12px;">{legend}</p>'
        '<table role="presentation" width="100%" cellspacing="6" cellpadding="0" '
        'style="border-collapse:separate;table-layout:fixed;min-width:640px;"><tr>' + ''.join(days) + '</tr></table>'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
        'style="border-collapse:collapse;margin-top:16px;">'
        f'<tr><th align="left" style="{cell}color:#61728a;">課程</th><th align="left" style="{cell}color:#61728a;">班別</th>'
        f'<th align="left" style="{cell}color:#61728a;">學分</th><th align="left" style="{cell}color:#61728a;">狀態</th></tr>'
        f'{listing}</table>'
        f'<p style="font-size:13px;margin:18px 0 6px;"><a href="{esc(link)}" style="color:#514bd5;">查看我的課表</a></p>'
        '<p style="font-size:12px;color:#8995a8;margin:0;">此信由 CourseFlow 選課系統寄出。</p></body></html>')


NOTICE_LABELS = {'ENROLLED': '加選成功', 'DROPPED': '退選成功', 'ALLOCATION': '初選分發結果',
                 'INITIAL_RECEIPT': '初選登記確認', 'TIMETABLE': '每週課表'}
# 分發結果在信中用中文顯示，不寫 ACCEPTED / REJECTED 這類代碼。
ALLOCATION_STATUS = {'ACCEPTED': '錄取', 'REJECTED': '未錄取'}


# 組出課表信、初選登記回條或分發結果通知的信件內容。
def build_notice(job):
    """Render a timetable, initial-registration receipt or allocation notice."""
    p = job['payload']
    notice_type = job['type']
    label = NOTICE_LABELS.get(notice_type, '選課通知')
    msg = EmailMessage()
    msg['From'], msg['To'] = sender(), job['email']
    msg['Subject'] = f'{p.get("term_code", "")} {label}'
    msg['Message-ID'] = make_msgid(idstring=f'outbox-{job["id"]}', domain='courseflow.example.test')
    content = [f'{p.get("term_code", "")} {label}']
    if notice_type == 'ALLOCATION':
        for result in p.get('results', []):
            status = ALLOCATION_STATUS.get(result['status'], result['status'])
            content.append(f'{result["code"]} {result["title"]}：{status} {result.get("reason") or ""}'.rstrip())
    elif notice_type == 'INITIAL_RECEIPT':
        content.append('以下班別已登記，等待初選分發。正式錄取以分發公布為準。')
        for section in p['sections']:
            content.append(f'{section["code"]} {section["title"]}（{section["section_no"]} 班）')
    elif notice_type == 'TIMETABLE':
        content.extend(timetable_email_lines(p))
    else:
        content.append(f'{p.get("code", "")} {p.get("title", "")}：{label}')
    path = p.get('url', '/applications')
    if job.get('term_id') and path in ('/applications', '/timetable'):
        path += '?' + urlencode({'term': job['term_id']})
    link = settings.app_origin.rstrip('/') + path
    content.append(f'\n查看我的課表 {link}' if notice_type == 'TIMETABLE' else '查看結果：' + link)
    content.append('\n此信由 CourseFlow 選課系統寄出。')
    msg.set_content('\n'.join(content))
    if notice_type == 'TIMETABLE':
        # 信箱支援 HTML 時顯示表格狀的週課表；純文字內容保留為備用版本。
        msg.add_alternative(timetable_email_html(p, link), subtype='html')
    return msg


# 依信件類型選擇：選課確認信（gmail.build_confirmation）、登入通知（build_login_alert）或其他通知（build_notice）。
def build_message(job):
    if job['type'] == CONFIRMATION_TYPE:
        return build_confirmation(job)
    return build_login_alert(job) if job['type'] == LOGIN_ALERT_TYPE else build_notice(job)


# 連線 SMTP → 升級 TLS → 登入；絕不使用明文登入。
def open_smtp():
    """Connect, upgrade to TLS and log in. Never falls back to plaintext login."""
    username, password = settings.smtp_user.strip(), smtp_password()
    if settings.smtp_host.strip().lower() == 'smtp.gmail.com' and not (username and password):
        raise SMTPConfigurationError('SMTP_NOT_CONFIGURED')
    implicit_tls = settings.smtp_port == 465  # Gmail also offers SSL on 465 instead of STARTTLS on 587
    use_starttls = settings.smtp_starttls and not implicit_tls
    if username and not (implicit_tls or use_starttls):
        raise SMTPConfigurationError('SMTP_AUTH_TLS_REQUIRED')
    try:
        if implicit_tls:
            smtp = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10,
                                    context=ssl.create_default_context())
        else:
            smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10)
    except OSError:
        raise SMTPConfigurationError('SMTP_UNREACHABLE', permanent=False) from None
    try:
        smtp.ehlo_or_helo_if_needed()
        if use_starttls:
            if not smtp.has_extn('starttls'):
                raise SMTPConfigurationError('SMTP_STARTTLS_UNSUPPORTED')
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        if username:
            if not smtp.has_extn('auth'):
                raise SMTPConfigurationError('SMTP_AUTH_UNSUPPORTED')
            try:
                smtp.login(username, password)
            except smtplib.SMTPAuthenticationError:
                raise SMTPConfigurationError('SMTP_AUTH_FAILED') from None
    except BaseException:
        smtp.close()
        raise
    return smtp


# 用 SMTP 寄出一封信。
def deliver_smtp(msg, event_id):
    with closing(open_smtp()) as smtp:
        smtp.send_message(msg)
        # A successful DATA reply means the server has accepted this message.
        # Failure to end the session must not cause the outbox to resend it.
        try:
            status, _ = smtp.quit()
            if status != 221:
                log.warning('SMTP_QUIT_REJECTED event_id=%s status=%s', event_id, status)
        except OSError as error:
            log.warning('SMTP_QUIT_FAILED event_id=%s error_class=%s', event_id, type(error).__name__)


# 寄出一封信（依 GMAIL_TRANSPORT 選 Gmail API 或 SMTP），回傳寄送憑證（訊息 ID）。
def deliver(job, *, transport=None):
    """Send one outbox event and return the message ID kept as delivery evidence."""
    address = recipient(job['email'])
    if address is None:
        raise RecipientError('RECIPIENT_UNDELIVERABLE')
    message = build_message({**job, 'email': address})
    if settings.gmail_transport == 'api':
        return send_message(message, transport=transport)
    deliver_smtp(message, job['id'])
    return 'smtp:' + message['Message-ID'].strip('<>')


# 寄送結束後更新狀態：成功 → SENT；失敗 → 排定重試或標成 FAILED。只有持有租用憑證的 Worker 能更新。
def finish(job, error=None, provider_message_id=None):
    with SessionLocal.begin() as db:
        at = now(db)
        values = {'claim_token': None, 'lease_until': None}
        if error is None:
            values.update(status='SENT', sent_at=at, last_error=None, provider_message_id=provider_message_id)
        else:
            # Configuration and authorization errors are recorded at once instead of retried.
            final = job['attempt_count'] >= 3 or getattr(error, 'permanent', False)
            values.update(status='FAILED' if final else 'PENDING', last_error=error_code(error)[:120])
            if not final:
                values['next_attempt_at'] = at + timedelta(minutes=1 if job['attempt_count'] == 1 else 5)
        return db.execute(update(NotificationOutbox).where(NotificationOutbox.id == job['id'],
            NotificationOutbox.claim_token == job['claim_token'], NotificationOutbox.status == 'PROCESSING').values(**values)).rowcount == 1


# 處理一封信：取出 → 寄送 → 更新狀態 → 記錄日誌（不記錄信件內容）。
def process_one():
    job = claim_one()
    if not job:
        return False
    if job.get('terminal'):
        return True
    error = provider_message_id = None
    try:
        provider_message_id = deliver(job)
    except Exception as exc:
        error = exc
    owned = finish(job, error, provider_message_id)
    log.info(json.dumps({'event_id': job['id'], 'type': job['type'], 'attempt': job['attempt_count'], 'owned': owned,
                         'transport': 'gmail_api' if settings.gmail_transport == 'api' else 'smtp',
                         'error_class': type(error).__name__ if error else None,
                         'error_code': error_code(error) if error else None,
                         'hint': (GMAIL_HINTS.get(error_code(error)) or SMTP_HINTS.get(error_code(error))
                                  or RECIPIENT_HINTS.get(error_code(error)))
                         if error else None}, ensure_ascii=False))
    return True


# 連續處理最多 limit 封信，沒有待寄的信就停止（測試與手動執行用）。
def run_once(limit=100):
    for _ in range(limit):
        if not process_one():
            break


# 命令列入口：--once 只跑一輪；否則持續輪詢待寄的信。
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(message)s')
    if args.once:
        run_once()
        return
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    while not stop.is_set():
        try:
            run_once()
        except Exception as error:
            log.error(json.dumps({'error_class': type(error).__name__}))
        stop.wait(2)


if __name__ == '__main__':
    main()
