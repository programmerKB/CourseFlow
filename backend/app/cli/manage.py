"""Operator commands for the teacher-specification acceptance steps.

  python -m app.cli.manage set-email --login student05 --email you@example.com
      Point a fictional demo account at an inbox you control before the AT-40 Gmail test.
  python -m app.cli.manage verify-email [--send-to you@example.com]
      Check the configured transport (Gmail SMTP login, or the Gmail API token and scope) and
      optionally send one test message. verify-gmail is the same command.
  python -m app.cli.manage credit-overloads
      List student terms whose active enrollments exceed the effective limit (min(limit, 18)).
  python -m app.cli.manage retry-failed [--error GMAIL_NOT_CONFIGURED]
      Queue FAILED emails again, e.g. after Gmail credentials were added or replaced.
  python -m app.cli.manage open-add-drop [--days 30]
      Move the 115-1 term to formal add/drop now: end initial registration if it is still open,
      publish the allocation (accepted registrations become enrollments and confirmation emails),
      and open add/drop for the given number of days.
"""
# 【檔案用途】維運指令（老師需求驗收時使用）。
#   verify-email     檢查 Gmail 設定並寄測試信（T-03）
#   set-email        修改示範帳號的 Email，讓你收得到確認信
#   retry-failed     重寄失敗的信
#   credit-overloads 列出已選超過 18 學分的學生（T-05）
#   open-add-drop    讓 115-1 從初選一步進入加退選
# 【執行方式】sudo docker compose exec api python -m app.cli.manage <指令>

import argparse
import json
import re
import smtplib
import sys
from contextlib import closing
from email.message import EmailMessage
from email.utils import make_msgid

import httpx
from sqlalchemy import select, text, update

from ..services import gmail
from .. import worker
from ..core.config import settings
from ..core.db import SessionLocal
from ..core.models import NotificationOutbox, RegistrationPeriod, User
from ..services import registration as reg
from ..services.registration import now

ADDRESS = re.compile(r'[^@\s<>"]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')


# 修改帳號的 Email（格式檢查後寫入）。
def set_email(login, address):
    address = address.strip()
    if not ADDRESS.fullmatch(address) or len(address) > 320:
        sys.exit('The email address is not valid.')
    with SessionLocal.begin() as db:
        user = db.scalar(select(User).where(User.login == login.strip().lower()))
        if user is None:
            sys.exit('No account uses that login.')
        user.email = address
    print(json.dumps({'login': user.login, 'role': user.role, 'email_updated': True}))


SETTING_HINTS = {
    'GMAIL_CLIENT_ID': 'Google Cloud Console → 憑證 → OAuth 用戶端（電腦版應用程式）的用戶端 ID，結尾是 .apps.googleusercontent.com',
    'GMAIL_CLIENT_SECRET': '同一個 OAuth 用戶端的密鑰（通常以 GOCSPX- 開頭），不要加引號或空白',
    'GMAIL_REFRESH_TOKEN': '執行 sudo python3 scripts/gmail-oauth.py --client-secrets <下載的 JSON> --sender <Gmail> --write-env .env --manual 會自動寫入（通常以 1// 開頭）',
    'GMAIL_SENDER': '授權時登入的 Gmail 帳號，例如 CourseFlow <you@gmail.com>',
}


SMTP_SETTING_HINTS = {
    'SMTP_HOST': 'Gmail 為 smtp.gmail.com',
    'SMTP_USER': '完整的 Gmail 地址，例如 you@gmail.com',
    'SMTP_PASSWORD': 'Google 帳戶 → 安全性 → 兩步驟驗證 → 應用程式密碼 產生的 16 碼密碼（不是 Gmail 登入密碼）',
    'SMTP_STARTTLS': 'Gmail 的 587 埠須設為 true（或改用 SMTP_PORT=465）',
}


# 列出缺少或不一致的 SMTP_* 設定名稱（不印出設定值）。
def smtp_problems():
    """Names of missing or inconsistent SMTP_* settings for Gmail; values are never printed."""
    host = settings.smtp_host.strip().lower()
    if host != 'smtp.gmail.com':
        return ['SMTP_HOST'] if not settings.smtp_user.strip() else []
    missing = [name for name, value in (('SMTP_USER', settings.smtp_user.strip()),
                                        ('SMTP_PASSWORD', worker.smtp_password())) if not value]
    if settings.smtp_port == 587 and not settings.smtp_starttls:
        missing.append('SMTP_STARTTLS')
    return missing


# 檢查 SMTP 設定並寄一封測試信。
def verify_smtp(send_to=None):
    problems = smtp_problems()
    preview = settings.smtp_host.strip().lower() != 'smtp.gmail.com' and not settings.smtp_user.strip()
    report = {'transport': 'smtp', 'host': settings.smtp_host, 'port': settings.smtp_port,
              'starttls': settings.smtp_starttls, 'implicit_tls': settings.smtp_port == 465, 'user': settings.smtp_user.strip() or None,
              'sender': gmail.sender(), 'mailpit_preview': preview, 'problems': problems}
    if preview:
        print('尚未設定 Gmail 帳號：通知信目前寄到 Mailpit 預覽信箱，不會寄到學生信箱。', file=sys.stderr)
    for name in problems:
        print(f'{name} 需要設定：{SMTP_SETTING_HINTS[name]}', file=sys.stderr)
    if problems:
        print('修改專案根目錄的 .env（不是 .env.example），再執行 sudo ./deploy.sh --skip-seed --no-build。', file=sys.stderr)
    message = None
    if send_to:
        message = EmailMessage()
        message['From'], message['To'] = gmail.sender(), send_to
        message['Subject'] = 'CourseFlow 寄信測試 Email test'
        message['Message-ID'] = make_msgid(domain='courseflow.example.test')
        message.set_content('這是 CourseFlow 的寄信測試。This test message was sent through Gmail SMTP.')
    try:
        if message is not None:
            worker.deliver_smtp(message, 'verify-email')
            report['message_id'] = 'smtp:' + message['Message-ID'].strip('<>')
        else:
            with closing(worker.open_smtp()) as smtp:
                smtp.quit()
        report['login'] = 'OK' if settings.smtp_user else 'NOT_USED'
    except worker.SMTPConfigurationError as error:
        report['error'] = error.code
    except smtplib.SMTPAuthenticationError:
        report['error'] = 'SMTP_AUTH_FAILED'
    except (OSError, smtplib.SMTPException):
        report['error'] = 'SMTP_UNREACHABLE'
    if 'error' in report:
        print(f'{report["error"]}：{worker.SMTP_HINTS.get(report["error"], "")}', file=sys.stderr)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if 'error' not in report and not problems and not preview else 1)


# 依設定的寄信方式（Gmail API 或 SMTP）寄測試信。
def verify_email(send_to=None):
    """Check the configured transport: Gmail SMTP (default) or the Gmail API."""
    if settings.gmail_transport == 'api':
        verify_gmail(send_to)
    else:
        verify_smtp(send_to)


# 檢查 Gmail API 設定、取得 access token，並寄一封測試信。
def verify_gmail(send_to=None):
    missing, malformed = gmail.setting_problems()
    report = {'transport': settings.gmail_transport, 'configured': settings.gmail_configured,
              'sender': settings.gmail_sender or None, 'missing': missing, 'malformed': malformed}
    for name in dict.fromkeys(missing + malformed):
        state = '未設定' if name in missing else '格式不正確'
        print(f'{name} {state}：{SETTING_HINTS[name]}', file=sys.stderr)
    if missing or malformed:
        print('修改專案根目錄的 .env（不是 .env.example），再執行 sudo ./deploy.sh --skip-seed --no-build。'
              '確認容器收到的欄位：sudo docker compose exec api python -m app.cli.manage verify-email', file=sys.stderr)
    try:
        with httpx.Client(timeout=10) as client:
            _, scope = gmail.access_token(client, force=True)
        report['token'] = 'OK'
        report['gmail_send_scope'] = gmail.SEND_SCOPE in scope.split()
        if send_to:
            message = EmailMessage()
            message['From'], message['To'] = settings.gmail_sender, send_to
            message['Subject'] = 'CourseFlow Gmail API test 寄信測試'
            message.set_content('This test message was sent with users.messages.send.')
            report['message_id'] = gmail.send_message(message)
    except gmail.GmailError as error:
        report['error'] = error.code
        print(f'{error.code}：{gmail.GMAIL_HINTS.get(error.code, "")}', file=sys.stderr)
    if report.get('token') == 'OK' and not report.get('gmail_send_scope'):
        print('授權沒有包含 gmail.send：重跑 scripts/gmail-oauth.py 並勾選「代表您傳送電子郵件」。', file=sys.stderr)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = report.get('token') == 'OK' and report.get('gmail_send_scope') and 'error' not in report
    sys.exit(0 if ok and not missing and not malformed else 1)


# 列出已選學分超過 min(個人上限, 18) 的學生學期（不會自動退選）。
def credit_overloads():
    with SessionLocal() as db:
        rows = db.execute(text('SELECT term_code, student_no, credit_limit, effective_credit_limit, enrolled_credits '
                               'FROM v_credit_limit_overloads ORDER BY term_code, student_no')).mappings().all()
    print(json.dumps([{key: str(value) for key, value in row.items()} for row in rows], ensure_ascii=False, indent=2))


# 把失敗的信改回待寄，讓 Worker 重寄（設定錯誤修好後使用）。
def retry_failed(error=None):
    """Configuration errors are not retried automatically; requeue them once the cause is fixed."""
    with SessionLocal.begin() as db:
        stmt = update(NotificationOutbox).where(NotificationOutbox.status == 'FAILED')
        if error:
            stmt = stmt.where(NotificationOutbox.last_error == error)
        count = db.execute(stmt.values(status='PENDING', attempt_count=0, next_attempt_at=now(db), last_error=None,
                                       claim_token=None, lease_until=None)).rowcount
    print(json.dumps({'requeued': count, 'error_filter': error}))


# 在同一個交易內：截止初選 → 執行分發 → 開放加退選（預設 30 天）。
def open_add_drop(days=30):
    """Take the public 115-1 term from initial registration to formal add/drop in one transaction."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    from .seed import uid
    term_id = settings.public_initial_term_id or uid('term/main')
    steps = []
    with SessionLocal.begin() as db:
        term = reg.get_term(db, term_id, 'update', public=False)
        initial = db.get(RegistrationPeriod, (term_id, 'INITIAL'))
        add_drop = db.get(RegistrationPeriod, (term_id, 'ADD_DROP'))
        if initial is None or add_drop is None:
            raise SystemExit('找不到 115-1 的初選或加退選時段，請先初始化此學期。')
        admin = db.scalar(select(User.id).where(User.role == 'ADMIN').order_by(User.login))
        at = reg.now(db)
        if at < initial.ends_at:
            previous = {'starts_at': initial.starts_at, 'ends_at': initial.ends_at}
            initial.starts_at, initial.ends_at = min(initial.starts_at, at - timedelta(minutes=1)), at
            reg.audit(db, admin, term_id, 'INITIAL_PERIOD_CONFIGURED', 'term', term_id,
                      {'previous': previous, 'starts_at': initial.starts_at, 'ends_at': at, 'reason': 'open_add_drop'})
            db.flush()
            steps.append('初選登記已截止')
        run = reg.allocate(db, term_id, admin)
        steps.append(f'分發已公布：錄取 {run["accepted_count"]} 筆、未錄取 {run["rejected_count"]} 筆')
        start = max(reg.now(db), initial.ends_at)
        previous = {'starts_at': add_drop.starts_at, 'ends_at': add_drop.ends_at}
        add_drop.starts_at, add_drop.ends_at = start, start + timedelta(days=days)
        reg.audit(db, admin, term_id, 'ADD_DROP_PERIOD_CONFIGURED', 'term', term_id,
                  {'previous': previous, 'starts_at': start, 'ends_at': add_drop.ends_at, 'reason': 'open_add_drop'})
        db.flush()
        phase = reg.phase(db, term)
        steps.append(f'加退選開放至 {add_drop.ends_at.astimezone(ZoneInfo("Asia/Taipei")):%Y/%m/%d %H:%M}（臺北時間）')
    print(json.dumps({'term': term.code, 'phase': phase, 'steps': steps}, ensure_ascii=False, indent=2))
    if settings.initial_start_at or settings.add_drop_start_at:
        print('.env 仍設定 INITIAL_* 或 ADD_DROP_*：下次部署時 INITIAL_* 會被略過、ADD_DROP_* 會覆寫加退選時段，'
              '不再需要時請從 .env 移除。', file=sys.stderr)


# 命令列入口：解析子指令並執行。
def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    email_command = commands.add_parser('set-email')
    email_command.add_argument('--login', required=True)
    email_command.add_argument('--email', required=True)
    for name in ('verify-email', 'verify-gmail'):  # verify-gmail kept for earlier instructions
        commands.add_parser(name).add_argument('--send-to')
    commands.add_parser('credit-overloads')
    retry_command = commands.add_parser('retry-failed')
    retry_command.add_argument('--error', help='Only requeue rows with this last_error code.')
    open_command = commands.add_parser('open-add-drop')
    open_command.add_argument('--days', type=int, default=30, choices=range(1, 181), metavar='1-180',
                              help='How long add/drop stays open (default 30 days).')
    args = parser.parse_args()
    if args.command == 'set-email':
        set_email(args.login, args.email)
    elif args.command in ('verify-email', 'verify-gmail'):
        verify_email(args.send_to)
    elif args.command == 'retry-failed':
        retry_failed(args.error)
    elif args.command == 'open-add-drop':
        open_add_drop(args.days)
    else:
        credit_overloads()


if __name__ == '__main__':
    main()
