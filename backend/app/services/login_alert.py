"""Login alert emails: device, IP address and time of every successful sign-in.

A successful login adds one LOGIN_ALERT row to the notification outbox in the login transaction
(event_key = login-alert:<session token hash>, so one session never sends twice); the worker sends
it later through the Gmail API or SMTP like every other notice. Failed logins send nothing.

Browsers never send the computer's host name, so the "device" is read from the User-Agent header
(plus the Sec-CH-UA-Platform-Version client hint, when the browser sends it, to tell Windows 11
from Windows 10). The client IP comes from X-Real-IP only when the request itself arrives from a
trusted proxy (LOGIN_ALERT_TRUSTED_PROXIES: the Nginx containers by name, or CIDR ranges); anyone
calling the API directly cannot choose the address that is reported.

Repeated logins from the same device and IP within QUIET_MINUTES send one alert, and one account
gets at most HOURLY_LIMIT alerts an hour, so scripted logins cannot use up the sender's Gmail quota.
"""
# 【檔案用途】登入通知信：每次成功登入，寄信告知裝置（作業系統 + 瀏覽器）、IP 位址與臺北時間。
#   裝置由 User-Agent 解析（瀏覽器不會傳電腦名稱）；IP 只在請求來自受信任的代理（Nginx）時才採用 X-Real-IP，
#   避免直接呼叫 API 時偽造標頭。寄信沿用 notification_outbox 與 worker，不拖慢登入。
#   同一裝置與 IP 10 分鐘內重複登入只寄一封、每個帳號每小時最多 10 封，避免被拿來灌信或用光寄信額度。
# 【呼叫者】api/auth.py（登入成功時排入通知）、worker.py（組出信件內容）

import ipaddress
import logging
import os
import re
import socket
import time
from datetime import timedelta
from email.message import EmailMessage
from email.utils import make_msgid

from sqlalchemy import DateTime, func, select

from ..core.config import settings
from ..core.models import NotificationOutbox
from .gmail import sender, taipei_time

LOGIN_ALERT_TYPE = 'LOGIN_ALERT'
USER_AGENT_LIMIT = 200
UNKNOWN_DEVICE = '未知裝置'
DEVICE_TYPES = {'desktop': '桌機', 'mobile': '手機', 'tablet': '平板'}

# 瀏覽器：依序比對，先比對會同時帶 Chrome/Safari 字樣的衍生瀏覽器（Edge、Opera 等）。
BROWSERS = [
    ('Edge', r'(?:Edg|EdgA|EdgiOS)/(\d+)'),
    ('Opera', r'(?:OPR|OPiOS)/(\d+)'),
    ('Samsung Internet', r'SamsungBrowser/(\d+)'),
    ('Firefox', r'(?:Firefox|FxiOS)/(\d+)'),
    ('Chrome', r'(?:HeadlessChrome|Chrome|CriOS)/(\d+)'),
    ('Safari', r'Version/(\d+)[\d.]*(?: Mobile/\w+)? Safari/'),
]
WINDOWS_VERSIONS = {'10.0': '10/11', '6.3': '8.1', '6.2': '8', '6.1': '7'}


# 去掉控制字元並截斷，原始 User-Agent 才能安全放進資料庫與信件內文。
def clean_user_agent(value):
    return re.sub(r'[\x00-\x1f\x7f]', '', value or '').strip()[:USER_AGENT_LIMIT]


# 作業系統（含版本，能取得才附上）。
def parse_os(ua, platform_version=''):
    if m := re.search(r'Windows NT (\d+\.\d+)', ua):
        version = WINDOWS_VERSIONS.get(m.group(1), '')
        if m.group(1) == '10.0' and (major := re.match(r'"?(\d+)', platform_version or '')):
            # Sec-CH-UA-Platform-Version: 13 and above is Windows 11, 1–10 is Windows 10.
            version = '11' if int(major.group(1)) >= 13 else '10'
        return f'Windows {version}'.strip()
    if m := re.search(r'(iPhone|iPad|iPod)[^)]*? OS (\d+)(?:_(\d+))?', ua):
        name = 'iPadOS' if m.group(1) == 'iPad' else 'iOS'
        return f'{name} {m.group(2)}' + (f'.{m.group(3)}' if m.group(3) else '')
    if m := re.search(r'Android(?: (\d+(?:\.\d+)?))?', ua):
        return f'Android {m.group(1)}' if m.group(1) else 'Android'
    if 'CrOS' in ua:
        return 'ChromeOS'
    if m := re.search(r'Mac OS X (\d+)[_.](\d+)(?:[_.](\d+))?', ua):
        # Browsers freeze the macOS version at 10.15.7, so that value says nothing about the real one.
        version = '.'.join(part for part in m.groups() if part)
        return 'macOS' if version == '10.15.7' else f'macOS {version}'
    if 'Macintosh' in ua:
        return 'macOS'
    if 'Linux' in ua or 'X11' in ua:
        return 'Linux'
    return ''


# 瀏覽器與主版本。
def parse_browser(ua):
    for name, pattern in BROWSERS:
        if m := re.search(pattern, ua):
            return f'{name} {m.group(1)}'
    return ''


# 裝置類型：桌機、手機或平板。
def parse_device_type(ua):
    if re.search(r'iPad|Tablet', ua) or ('Android' in ua and 'Mobile' not in ua):
        return 'tablet'
    if re.search(r'Mobile|iPhone|iPod', ua):
        return 'mobile'
    return 'desktop'


# 由 User-Agent 解析出易讀的裝置名稱，例如「Windows 11 · Chrome 131」。
def parse_user_agent(user_agent, platform_version=''):
    ua = clean_user_agent(user_agent)
    os_name, browser = parse_os(ua, platform_version), parse_browser(ua)
    device = ' · '.join(part for part in (os_name, browser) if part) or UNKNOWN_DEVICE
    return {'device': device, 'os': os_name, 'browser': browser,
            'device_type': parse_device_type(ua) if device != UNKNOWN_DEVICE else '', 'user_agent': ua}


_resolved = {}
RESOLVE_SECONDS = 30
# 同一帳號、同一裝置與 IP 在這段時間內再登入不重寄；每個帳號每小時最多寄這麼多封。
# Without a limit anyone with a working account could script logins and use up the sender's Gmail
# sending quota (demo accounts all mail the same inbox), which would also stop registration notices.
QUIET_MINUTES = 10
HOURLY_LIMIT = 10
log = logging.getLogger('courses.login_alert')


# 主機名稱目前的 IP（例如 Docker 的 frontend 服務），查詢結果（含查不到）快取 30 秒。
def resolve(host):
    cached = _resolved.get(host)
    if cached is None or cached[0] < time.monotonic():
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
        except OSError:
            addresses = set()  # e.g. the https service only exists with --https
        cached = (time.monotonic() + RESOLVE_SECONDS, [ipaddress.ip_network(a.split('%')[0]) for a in addresses])
        _resolved[host] = cached
    return cached[1]


# 連線來源是否為受信任的代理：先比對 CIDR，再依序查主機名稱，比對到就停（不查用不到的名稱）。
def from_trusted_proxy(peer):
    hosts = []
    for entry in (part.strip() for part in settings.login_alert_trusted_proxies.split(',')):
        if not entry:
            continue
        try:
            if peer in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            hosts.append(entry)
        except TypeError:
            continue  # IPv4 peer against an IPv6 range, or the reverse
    return any(peer in network for host in hosts for network in resolve(host) if network.version == peer.version)


# 字串轉成 IP 位址（IPv4-mapped IPv6 轉回 IPv4）；不是 IP 時回 None。
def parse_ip(value):
    try:
        address = ipaddress.ip_address((value or '').strip().split('%')[0])
    except ValueError:
        return None
    return (address.ipv4_mapped or address) if address.version == 6 else address


# 使用者的真實 IP：請求來自受信任的代理才採用它填的 X-Real-IP，否則用連線來源位址。
def client_ip(request):
    peer = parse_ip(request.client.host if request.client else '')
    if peer is not None and from_trusted_proxy(peer):
        forwarded = parse_ip(request.headers.get('x-real-ip'))
        if forwarded is not None:
            return forwarded
    return peer


_gateway = []


# 在 Docker 容器內時，預設閘道就是 Docker 主機本身：從主機（VM）連 localhost 的請求經 Docker 轉送，
# 來源會是這個位址。不在容器內時回 None。
def docker_host_gateway():
    if not _gateway:
        address = None
        try:
            if os.path.exists('/.dockerenv'):
                with open('/proc/net/route') as routes:
                    for line in routes.readlines()[1:]:
                        fields = line.split()
                        if len(fields) > 2 and fields[1] == '00000000':
                            address = ipaddress.IPv4Address(int(fields[2], 16).to_bytes(4, 'little'))
                            break
        except (OSError, ValueError):
            address = None
        _gateway.append(address)
    return _gateway[0]


# IP 的網路類型：本機、本機（Docker 主機）、區域網路，或空字串（公開網路）。
def network_label(address):
    if address is None:
        return ''
    if address.is_loopback:
        return '本機'
    if address == docker_host_gateway():
        return '本機（Docker 主機）'
    if address.is_private or address.is_link_local:
        return '區域網路'
    return ''


# 是否略過這次通知：同一裝置與 IP 在短時間內已通知過，或這個帳號一小時內已寄滿上限。
def recently_alerted(db, user_id, payload, logged_in_at):
    at = NotificationOutbox.payload['logged_in_at'].astext.cast(DateTime(timezone=True))
    recent = select(func.count()).select_from(NotificationOutbox).where(
        NotificationOutbox.type == LOGIN_ALERT_TYPE, NotificationOutbox.recipient_user_id == user_id)
    same_device = db.scalar(recent.where(
        at > logged_in_at - timedelta(minutes=QUIET_MINUTES),
        NotificationOutbox.payload['ip'].astext == payload['ip'],
        NotificationOutbox.payload['user_agent'].astext == payload['user_agent']))
    return bool(same_device) or db.scalar(recent.where(at > logged_in_at - timedelta(hours=1))) >= HOURLY_LIMIT


# 登入成功時，在同一筆交易排入登入通知（同一個 Session 只會有一封）。這裡出任何錯都只記錄、不影響登入。
def queue_login_alert(db, user, token_hash, request, logged_in_at):
    if not settings.login_alert_enabled:
        return None
    try:
        parsed = parse_user_agent(request.headers.get('user-agent'), request.headers.get('sec-ch-ua-platform-version'))
        address = client_ip(request)
        label = network_label(address)
        payload = {**parsed, 'ip': str(address) if address else '', 'is_private_ip': bool(label), 'network': label,
                   'logged_in_at': logged_in_at.isoformat(), 'login': user['login'],
                   'display_name': user['display_name']}
        with db.begin_nested():
            if recently_alerted(db, user['id'], payload, logged_in_at):
                return None
            row = NotificationOutbox(event_key=f'login-alert:{token_hash}', term_id=None,
                                     recipient_user_id=user['id'], type=LOGIN_ALERT_TYPE, payload=payload)
            db.add(row)
            db.flush()
        return row
    except Exception:  # noqa: BLE001 - a login alert must never block the login itself
        log.exception('login alert not queued')
        return None


# 組出登入通知信（不含任何 Session 資訊或登入連結）。
def build_login_alert(job):
    p = job['payload']
    device = p.get('device') or UNKNOWN_DEVICE
    device_type = DEVICE_TYPES.get(p.get('device_type') or '')
    network = p.get('network') or ''
    message = EmailMessage()
    message['From'], message['To'] = sender(), job['email']
    message['Subject'] = f'CourseFlow 登入通知：{device}'
    message['Message-ID'] = make_msgid(idstring=f'outbox-{job["id"]}', domain='courseflow.example.test')
    lines = [f'您好，{p.get("display_name") or p.get("login", "")}：', '',
             f'您的 CourseFlow 帳號（{p.get("login", "")}）剛剛登入。', '',
             f'時間：{taipei_time(p.get("logged_in_at", ""))}（臺北時間）',
             f'裝置：{device}' + (f'（{device_type}）' if device_type else ''),
             f'IP 位址：{p.get("ip") or "無法取得"}' + (f'（{network}）' if network else '')]
    if device == UNKNOWN_DEVICE and p.get('user_agent'):
        lines.append(f'瀏覽器識別字串：{p["user_agent"]}')
    lines += ['', '如果這是您本人，不需要做任何事。',
              '如果不是您本人，請立即通知系統管理員重設密碼。', '',
              '此信由 CourseFlow 選課系統寄出。']
    message.set_content('\n'.join(lines))
    return message
