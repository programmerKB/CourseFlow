"""Gmail API delivery, the default transport (teacher item T-03: "Email Service: Gmail API").

GMAIL_TRANSPORT=smtp switches to Gmail SMTP with an app password (see worker.deliver_smtp). The
message builders below are shared by both transports.

The worker exchanges the configured OAuth refresh token for an access token with the
``https://www.googleapis.com/auth/gmail.send`` scope, then calls ``users.messages.send``
with a base64url-encoded RFC 2822 message. Google's message ID is stored as delivery
evidence. Only fixed error codes are stored; provider responses can contain private data.
"""
# 【檔案用途】Gmail API 寄信（預設寄信方式）與選課確認信內容。
# 【對應老師需求】T-03 選課成功後寄確認信（Email Service: Gmail API）。
# 【流程】用 refresh token 換 access token → 組信件（MIME）→ 呼叫 users.messages.send → 保存 Gmail 訊息 ID。
# 【呼叫者】worker.py（寄信）、cli/manage.py（verify-email 測試寄信）

import base64
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from email.message import EmailMessage
from email.utils import make_msgid
from urllib.parse import urlencode

import httpx

from ..core.config import settings
from .timetable_mail import esc, html_document, section_key, timetable_lines, week_grid_html

TOKEN_URL = 'https://oauth2.googleapis.com/token'
SEND_URL = 'https://gmail.googleapis.com/gmail/v1/users/me/messages/send'
SEND_SCOPE = 'https://www.googleapis.com/auth/gmail.send'
DAYS = '一二三四五六日'
TAIPEI = ZoneInfo('Asia/Taipei')
# Used only when no sending account is configured (the Mailpit preview).
PREVIEW_SENDER = 'CourseFlow 選課通知 <courseflow@example.test>'
GMAIL_HINTS = {
    'GMAIL_NOT_CONFIGURED': '尚未設定 GMAIL_CLIENT_ID、GMAIL_CLIENT_SECRET、GMAIL_REFRESH_TOKEN、GMAIL_SENDER。'
                            '設定後重建 api 與 worker，再執行 python -m app.cli.manage retry-failed 重寄。',
    'GMAIL_AUTH_FAILED': 'OAuth 用戶端或 refresh token 無效或已撤銷，請以 scripts/gmail-oauth.py 重新取得。',
    'GMAIL_API_DISABLED': '這個 OAuth 用戶端所屬的 Google Cloud 專案沒有啟用 Gmail API。到同一個專案的「API 和服務 → 程式庫」'
                          '啟用 Gmail API，等幾分鐘後執行 manage retry-failed 重寄。',
    'GMAIL_SCOPE_MISSING': '授權沒有包含「代表您傳送電子郵件」(gmail.send)。重跑 scripts/gmail-oauth.py 並勾選該權限。',
    'GMAIL_FORBIDDEN': 'Google 拒絕寄信（403）。確認 Gmail API 已在 OAuth 用戶端所屬專案啟用，GMAIL_SENDER 是授權時登入的帳號。',
    'GMAIL_REJECTED': 'Gmail API 拒絕這封信（例如收件地址無效），請檢查收件人信箱。',
    'GMAIL_RATE_LIMITED': '超過 Gmail API 速率或每日寄信上限，稍後會自動重試。',
    'GMAIL_TIMEOUT': '連線 Gmail API 逾時，稍後會自動重試。',
    'GMAIL_UNAVAILABLE': 'Gmail API 暫時無法使用，稍後會自動重試。',
    'GMAIL_INVALID_RESPONSE': 'Gmail API 回應格式不正確，稍後會自動重試。',
}


# Gmail 寄送錯誤：permanent=True 的錯誤（設定、授權、被拒）不重試。
class GmailError(Exception):
    """``permanent`` errors (configuration, authorization, rejected message) are not retried."""
    # 記錄錯誤代碼與是否為永久錯誤。
    def __init__(self, code, *, permanent):
        self.code = code
        self.permanent = permanent
        super().__init__(code)


_token_lock = threading.Lock()
_token_cache: dict = {}


# 列出缺少或格式錯誤的 GMAIL_* 設定名稱（只回名稱，不回傳也不記錄設定值）。
def setting_problems():
    """Names of missing or malformed GMAIL_* settings. Values are never returned or logged."""
    values = {'GMAIL_CLIENT_ID': settings.gmail_client_id.strip(),
              'GMAIL_CLIENT_SECRET': settings.gmail_client_secret.get_secret_value().strip(),
              'GMAIL_REFRESH_TOKEN': settings.gmail_refresh_token.get_secret_value().strip(),
              'GMAIL_SENDER': settings.gmail_sender.strip()}
    missing = [name for name, value in values.items() if not value]
    malformed = []
    if values['GMAIL_CLIENT_ID'] and not values['GMAIL_CLIENT_ID'].endswith('.apps.googleusercontent.com'):
        malformed.append('GMAIL_CLIENT_ID')
    if any(value.startswith(('<', '"', "'")) or ' ' in value
           for value in (values['GMAIL_CLIENT_SECRET'], values['GMAIL_REFRESH_TOKEN'])):
        malformed.extend(name for name in ('GMAIL_CLIENT_SECRET', 'GMAIL_REFRESH_TOKEN')
                         if values[name].startswith(('<', '"', "'")) or ' ' in values[name])
    sender_value = values['GMAIL_SENDER']
    address = sender_value[sender_value.find('<') + 1:sender_value.rfind('>')] if '<' in sender_value else sender_value
    # Gmail only sends as the authorized account; a placeholder such as 你的帳號@gmail.com cannot be it.
    if sender_value and ('@' not in address or not address.isascii() or ' ' in address.strip()):
        malformed.append('GMAIL_SENDER')
    return missing, malformed


# Outbox 存的是 UTC 時間，信件中顯示臺北時間。
def taipei_time(value):
    """The outbox stores ISO timestamps in UTC; students read Taipei time everywhere else."""
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return str(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(TAIPEI).strftime('%Y/%m/%d %H:%M')


# 寄件者地址（Gmail 只能用授權的帳號或別名寄信）。
def sender():
    """Gmail only sends as the signed-in account (SMTP) or the authorized account/alias (API)."""
    if settings.gmail_transport == 'api':
        return settings.gmail_sender.strip() or PREVIEW_SENDER
    return settings.smtp_from.strip() or settings.smtp_user.strip() or PREVIEW_SENDER


OPERATION_LABELS = {'ADD': '即時加選', 'PLAN': '試排批次加選', 'ALLOCATION': '初選分發錄取'}
SUBJECT_VERBS = {'ADD': '加選', 'PLAN': '加選', 'ALLOCATION': '分發錄取'}


def meeting_text(meeting):
    return (f'週{DAYS[meeting["weekday"] - 1]} {meeting["start_time"][:5]}–{meeting["end_time"][:5]}'
            f' {meeting.get("room") or ""}').rstrip()


def confirmation_headers(job, subject):
    message = EmailMessage()
    message['From'] = sender()
    message['To'] = job['email']
    message['Subject'] = subject
    message['Message-ID'] = make_msgid(idstring=f'outbox-{job["id"]}', domain='courseflow.example.test')
    return message


def timetable_link(job):
    p = job['payload']
    return settings.app_origin.rstrip('/') + (p.get('url') or '/timetable?' + urlencode({'term': job['term_id']}))


# 組出選課確認信：選課同學（姓名、學號）、這次加選的課、本學期學分，以及目前的完整課表
#   （HTML 版為和「寄送課表」相同的週課表，這次加選的課加上標記；純文字版列出課程清單）。
def build_confirmation(job):
    """Render one confirmation. ``job`` carries the outbox payload and recipient address."""
    p = job['payload']
    if 'timetable' not in p:
        return build_legacy_confirmation(job)  # queued before v3.6.9: no name or timetable in the payload
    items, operation = p['items'], p['operation']
    name, number = p.get('student_name') or '', p.get('student_no') or ''
    label = OPERATION_LABELS.get(operation, '正式選課')
    mark = '本次錄取' if operation == 'ALLOCATION' else '本次加選'
    highlight = {section_key(item) for item in items}
    timetable = {**p['timetable'], 'total_credits': p['total_credits'], 'credit_limit': p['credit_limit']}
    courses = (f'{items[0]["code"]} {items[0]["section_no"]}' + (f' 等 {len(items)} 門' if len(items) > 1 else '')
               if items else '')
    who = f'{name}（{number}）' if number else name
    subject = f'{p["term_code"]} 選課確認：{who}' + f'{SUBJECT_VERBS.get(operation, "選課")} {courses}'.strip()
    message = confirmation_headers(job, subject + '｜Course registration confirmed')
    link = timetable_link(job)
    submitted = f'{taipei_time(p["submitted_at"])}（臺北時間 Taipei time）'
    credits = f'本學期已選 {p["total_credits"]} / 上限 {p["credit_limit"]} 學分'
    credits_en = f'Registered: {p["total_credits"]} / {p["credit_limit"]} credits'
    greeting = f'{name}（學號 {number}）您好：' if number else f'{name} 您好：'
    greeting_en = f'Dear {name} ({number}),' if number else f'Dear {name},'

    lines = [greeting, greeting_en, '', f'您已完成 {p["term_code"]} 正式選課（{label}）：',
             'The following sections are now in your timetable:']
    for item in items:
        lines.append(f'  ✔ {item["code"]} {item["title"]} {item["section_no"]} 班 · {item["credits"]} 學分'
                     f' · {item["school_name"]} {item["department_name"]}')
        lines.extend('    ' + meeting_text(meeting) for meeting in item.get('meetings', []))
    lines += ['', credits, credits_en, '', '【目前課表 Current timetable】',
              *timetable_lines(timetable, highlight=highlight, mark=mark, hide_empty_pending=True),
              '', f'提交時間 Submitted at: {submitted}', '查看我的課表 View my timetable: ' + link,
              '', '此信由 CourseFlow 選課系統寄出。']
    message.set_content('\n'.join(lines))

    added = ''.join(
        f'<li style="margin:0 0 6px;"><span style="color:#2f8a57;font-weight:bold;">✔</span> '
        f'<b>{esc(item["code"])} {esc(item["title"])}</b> {esc(item["section_no"])} 班 · {esc(item["credits"])} 學分'
        f' · {esc(item["school_name"])} {esc(item["department_name"])}'
        + ''.join(f'<br><span style="font-size:13px;color:#61728a;">{esc(meeting_text(meeting))}</span>'
                  for meeting in item.get('meetings', [])) + '</li>'
        for item in items)
    body = (
        f'<p style="font-size:15px;margin:0 0 4px;">{esc(greeting)}</p>'
        f'<p style="font-size:13px;color:#61728a;margin:0 0 14px;">{esc(greeting_en)}</p>'
        f'<p style="margin:0 0 6px;">您已完成 {esc(p["term_code"])} 正式選課（{esc(label)}）：'
        '<span style="font-size:13px;color:#61728a;">The following sections are now in your timetable:</span></p>'
        f'<ul style="list-style:none;padding:0;margin:0 0 14px;">{added}</ul>'
        '<p style="background:#eef0ff;border-radius:8px;padding:10px 14px;margin:0 0 18px;color:#2b2a7a;">'
        f'<span style="font-size:18px;font-weight:bold;">{esc(credits)}</span>'
        f'<br><span style="font-size:13px;">{esc(credits_en)}</span></p>'
        '<h3 style="font-size:16px;margin:0 0 4px;">目前課表 <span style="font-size:13px;color:#61728a;">'
        'Current timetable</span></h3>'
        '<p style="font-size:13px;color:#61728a;margin:0 0 10px;">上課時間以臺北時間顯示</p>'
        + week_grid_html(timetable, highlight=highlight, mark=mark)
        + f'<p style="font-size:13px;color:#61728a;margin:14px 0 0;">提交時間 Submitted at: {esc(submitted)}</p>')
    message.add_alternative(html_document(body, link, '查看我的課表 View my timetable'), subtype='html')
    return message


# v3.6.9 以前排入的確認信（payload 沒有姓名與課表）：照原本的格式寄出。
def build_legacy_confirmation(job):
    p = job['payload']
    message = confirmation_headers(job, f'{p["term_code"]} 選課確認 Course registration confirmed')
    label = OPERATION_LABELS.get(p['operation'], '正式選課')
    lines = [f'{p["term_code"]} 選課確認（{label}）', '',
             '下列課程已完成正式選課（ENROLLED）：', 'The following sections are now in your timetable:']
    for item in p['items']:
        lines.append(f'• {item["code"]} {item["title"]} 第 {item["section_no"]} 班 · {item["credits"]} 學分'
                     f' · {item["school_name"]} {item["department_name"]}')
        lines.extend('  ' + meeting_text(meeting) for meeting in item.get('meetings', []))
    lines += ['', f'本學期正式選課合計 {p["total_credits"]} 學分（上限 {p["credit_limit"]} 學分）。',
              f'Registered total: {p["total_credits"]} of {p["credit_limit"]} credits.',
              f'提交時間 Submitted at: {taipei_time(p["submitted_at"])}（臺北時間 Taipei time）']
    lines += ['', '查看我的課表 View my timetable: ' + timetable_link(job), '', '此信由 CourseFlow 選課系統寄出。']
    message.set_content('\n'.join(lines))
    return message


# 信件轉成 Gmail API 要求的 base64url 字串。
def encode(message):
    return base64.urlsafe_b64encode(message.as_bytes()).decode('ascii').rstrip('=')


# Google's fixed error reasons (never free text) mapped to CourseFlow codes: (code, permanent).
GOOGLE_REASONS = {
    'accessNotConfigured': ('GMAIL_API_DISABLED', True), 'SERVICE_DISABLED': ('GMAIL_API_DISABLED', True),
    'insufficientPermissions': ('GMAIL_SCOPE_MISSING', True),
    'ACCESS_TOKEN_SCOPE_INSUFFICIENT': ('GMAIL_SCOPE_MISSING', True),
    'rateLimitExceeded': ('GMAIL_RATE_LIMITED', False), 'userRateLimitExceeded': ('GMAIL_RATE_LIMITED', False),
    'dailyLimitExceeded': ('GMAIL_RATE_LIMITED', False), 'RATE_LIMIT_EXCEEDED': ('GMAIL_RATE_LIMITED', False),
}


# 讀出 Google API 錯誤回應中的錯誤原因代碼（忽略可能含個資的文字說明）。
def google_reasons(response):
    """The machine-readable reasons in a Google API error body; the human message is ignored."""
    try:
        error = response.json().get('error', {})
    except (ValueError, AttributeError):
        return []
    if not isinstance(error, dict):
        return []
    reasons = [item.get('reason') for item in error.get('errors', []) if isinstance(item, dict)]
    reasons += [item.get('reason') for item in error.get('details', []) if isinstance(item, dict)]
    return [reason for reason in reasons if isinstance(reason, str)]


# 依 HTTP 狀態碼與原因代碼，轉成固定的 GmailError（例如 GMAIL_API_DISABLED）。
def _status_error(response, *, auth_step):
    status = response.status_code
    if not auth_step:
        for reason in google_reasons(response):
            if reason in GOOGLE_REASONS:
                code, permanent = GOOGLE_REASONS[reason]
                return GmailError(code, permanent=permanent)
    if status in (408, 429):
        return GmailError('GMAIL_RATE_LIMITED' if status == 429 else 'GMAIL_TIMEOUT', permanent=False)
    if status >= 500:
        return GmailError('GMAIL_UNAVAILABLE', permanent=False)
    if auth_step:
        # invalid_grant / invalid_client: the refresh token or client must be replaced.
        return GmailError('GMAIL_AUTH_FAILED', permanent=True)
    if status == 401:
        return GmailError('GMAIL_AUTH_FAILED', permanent=False)  # token may have expired; refresh and retry
    if status == 403:
        return GmailError('GMAIL_FORBIDDEN', permanent=True)
    return GmailError('GMAIL_REJECTED', permanent=True)


# 用 refresh token 向 Google 換取 access token（有快取，過期前重複使用）。
def access_token(client, *, force=False):
    if not settings.gmail_configured:
        raise GmailError('GMAIL_NOT_CONFIGURED', permanent=True)
    with _token_lock:
        cached = _token_cache.get('token')
        if cached and not force and cached[1] > time.monotonic() + 60:
            return cached[0], cached[2]
        try:
            response = client.post(TOKEN_URL, data={
                'client_id': settings.gmail_client_id.strip(),
                'client_secret': settings.gmail_client_secret.get_secret_value().strip(),
                'refresh_token': settings.gmail_refresh_token.get_secret_value().strip(),
                'grant_type': 'refresh_token',
            })
        except httpx.TimeoutException:
            raise GmailError('GMAIL_TIMEOUT', permanent=False) from None
        except httpx.HTTPError:
            raise GmailError('GMAIL_UNAVAILABLE', permanent=False) from None
        if response.status_code != 200:
            raise _status_error(response, auth_step=True)
        try:
            data = response.json()
            token, lifetime, scope = data['access_token'], int(data.get('expires_in', 3600)), data.get('scope', '')
        except (ValueError, KeyError, TypeError):
            raise GmailError('GMAIL_AUTH_FAILED', permanent=False) from None
        _token_cache['token'] = (token, time.monotonic() + lifetime, scope)
        return token, scope


# 呼叫 Gmail API users.messages.send 寄出信件，回傳 Gmail 訊息 ID（寄送憑證）。
def send_message(message, *, transport=None):
    """Send through ``users.messages.send``; return Gmail's message ID."""
    with httpx.Client(timeout=10, transport=transport) as client:
        token, _ = access_token(client)
        for attempt in (1, 2):
            try:
                response = client.post(SEND_URL, json={'raw': encode(message)},
                                       headers={'Authorization': f'Bearer {token}'})
            except httpx.TimeoutException:
                raise GmailError('GMAIL_TIMEOUT', permanent=False) from None
            except httpx.HTTPError:
                raise GmailError('GMAIL_UNAVAILABLE', permanent=False) from None
            if response.status_code == 401 and attempt == 1:
                token, _ = access_token(client, force=True)
                continue
            if response.status_code != 200:
                raise _status_error(response, auth_step=False)
            try:
                message_id = response.json()['id']
            except (ValueError, KeyError, TypeError):
                raise GmailError('GMAIL_INVALID_RESPONSE', permanent=False) from None
            if not isinstance(message_id, str) or not message_id or len(message_id) > 200:
                raise GmailError('GMAIL_INVALID_RESPONSE', permanent=False)
            return message_id
    raise GmailError('GMAIL_AUTH_FAILED', permanent=False)


# 清除 access token 快取（測試與換設定時使用）。
def clear_token_cache():
    with _token_lock:
        _token_cache.clear()
