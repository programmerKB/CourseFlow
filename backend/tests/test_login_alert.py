# 【測試內容】登入通知信：User-Agent 解析、真實 IP 與受信任代理、登入時寫入 Outbox、失敗與關閉時不寄、
#   Worker 寄出的信件內容、Gmail 暫時失敗重試、管理頁列表與 retry-failed。

import base64
import email
import hashlib
import json
from email import policy
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app import worker
from app.cli import manage
from app.cli.seed import uid
from app.core import auth
from app.core.auth import COOKIE_NAME
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.models import AuthSession, NotificationOutbox, User
from app.main import app
from app.services import gmail, login_alert

CHROME_WINDOWS = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                  'Chrome/131.0.0.0 Safari/537.36')


@pytest.mark.parametrize(('user_agent', 'hint', 'device', 'device_type'), [
    (CHROME_WINDOWS, '', 'Windows 10/11 · Chrome 131', 'desktop'),
    (CHROME_WINDOWS, '"15.0.0"', 'Windows 11 · Chrome 131', 'desktop'),
    (CHROME_WINDOWS, '"10.0.0"', 'Windows 10 · Chrome 131', 'desktop'),
    (CHROME_WINDOWS + ' Edg/131.0.2903.70', '', 'Windows 10/11 · Edge 131', 'desktop'),
    (CHROME_WINDOWS + ' OPR/115.0.0.0', '', 'Windows 10/11 · Opera 115', 'desktop'),
    ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 '
     'Safari/605.1.15', '', 'macOS · Safari 17', 'desktop'),
    ('Mozilla/5.0 (Macintosh; Intel Mac OS X 14.5; rv:133.0) Gecko/20100101 Firefox/133.0', '',
     'macOS 14.5 · Firefox 133', 'desktop'),
    ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) '
     'Version/17.4 Mobile/15E148 Safari/604.1', '', 'iOS 17.4 · Safari 17', 'mobile'),
    ('Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) '
     'CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1', '', 'iOS 18.1 · Chrome 131', 'mobile'),
    ('Mozilla/5.0 (iPad; CPU OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 '
     'Mobile/15E148 Safari/604.1', '', 'iPadOS 17.4 · Safari 17', 'tablet'),
    ('Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 '
     'Mobile Safari/537.36', '', 'Android 14 · Chrome 131', 'mobile'),
    ('Mozilla/5.0 (Linux; Android 13; SM-X710) AppleWebKit/537.36 (KHTML, like Gecko) '
     'SamsungBrowser/26.0 Chrome/122.0.0.0 Safari/537.36', '', 'Android 13 · Samsung Internet 26', 'tablet'),
    ('Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0', '', 'Linux · Firefox 133', 'desktop'),
    ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/131.0.6778.33 '
     'Safari/537.36', '', 'Linux · Chrome 131', 'desktop'),
    ('Mozilla/5.0 (X11; CrOS x86_64 14541.0.0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 '
     'Safari/537.36', '', 'ChromeOS · Chrome 131', 'desktop'),
    ('curl/8.5.0', '', '未知裝置', ''),
    ('', '', '未知裝置', ''),
    (None, '', '未知裝置', ''),
])
def test_user_agent_becomes_a_readable_device_name(user_agent, hint, device, device_type):
    parsed = login_alert.parse_user_agent(user_agent, hint)
    assert (parsed['device'], parsed['device_type']) == (device, device_type)


def test_raw_user_agent_is_cleaned_and_truncated():
    parsed = login_alert.parse_user_agent('evil\r\nBcc: x@example.com ' + 'a' * 500)
    assert '\n' not in parsed['user_agent'] and '\r' not in parsed['user_agent']
    assert len(parsed['user_agent']) == 200 and parsed['device'] == '未知裝置'


def fake_request(peer, real_ip=None):
    headers = {'x-real-ip': real_ip} if real_ip is not None else {}
    return SimpleNamespace(client=SimpleNamespace(host=peer) if peer else None, headers=headers)


@pytest.fixture
def trusted(monkeypatch):
    login_alert._resolved.clear()

    def use(value):
        monkeypatch.setattr(settings, 'login_alert_trusted_proxies', value)
    yield use
    login_alert._resolved.clear()


def test_real_ip_comes_from_trusted_proxies_only(trusted, monkeypatch):
    ip = lambda *args: str(login_alert.client_ip(fake_request(*args)))
    trusted('127.0.0.1,::1')  # the default: only a proxy on this machine
    assert ip('127.0.0.1', '192.168.252.1') == '192.168.252.1'
    assert ip('::1', '2404:6800:4012::200e') == '2404:6800:4012::200e'
    assert ip('::ffff:127.0.0.1', '10.0.0.8') == '10.0.0.8'  # IPv4-mapped peer
    # Straight to the API (Docker publishes 127.0.0.1:8000 through the bridge gateway): the header is ignored.
    assert ip('172.18.0.1', '203.0.113.9') == '172.18.0.1'
    assert ip('192.168.252.1', '8.8.8.8') == '192.168.252.1'
    assert ip('127.0.0.1', 'not-an-ip') == '127.0.0.1' and ip('127.0.0.1') == '127.0.0.1'
    assert login_alert.client_ip(fake_request(None, '8.8.8.8')) is None

    trusted('172.16.0.0/12')
    assert ip('172.18.0.1', '192.168.252.1') == '192.168.252.1'

    # Docker deployments name the Nginx containers; only their current addresses are trusted.
    calls = []

    def resolve(host, port):
        calls.append(host)
        if host == 'frontend':
            return [(2, 1, 6, '', ('172.18.0.5', 0))]
        raise OSError('unknown host')  # the https service only runs with --https
    monkeypatch.setattr(login_alert.socket, 'getaddrinfo', resolve)
    trusted('frontend,https')
    assert ip('172.18.0.5', '192.168.252.1') == '192.168.252.1'
    assert ip('172.18.0.9', '192.168.252.1') == '172.18.0.9'
    assert ip('172.18.0.5', '::ffff:192.168.252.7') == '192.168.252.7'
    assert calls.count('frontend') == 1  # cached between requests
    # Requests from the frontend container never wait for the https name, which may not exist.
    calls.clear()
    login_alert._resolved.clear()
    assert ip('172.18.0.5', '192.168.252.1') == '192.168.252.1' and calls == ['frontend']


@pytest.mark.parametrize(('address', 'label'), [
    ('127.0.0.1', '本機'), ('::1', '本機'), ('192.168.252.1', '區域網路'), ('10.1.2.3', '區域網路'),
    ('172.20.0.1', '區域網路'), ('fd12:3456::1', '區域網路'), ('fe80::1', '區域網路'),
    ('8.8.8.8', ''), ('2404:6800:4012::200e', ''),
])
def test_network_label(address, label):
    assert login_alert.network_label(login_alert.parse_ip(address)) == label


# TestClient always reports the peer as "testclient"; set a real address like a proxy connection would.
def with_peer(asgi, host):
    async def wrapped(scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            scope = {**scope, 'client': (host, 50000)}
        await asgi(scope, receive, send)
    return wrapped


@pytest.fixture
def proxied(monkeypatch, trusted):
    monkeypatch.setattr(settings, 'login_alert_enabled', True)
    trusted('127.0.0.1,::1')
    with TestClient(with_peer(app, '127.0.0.1')) as c:
        yield c


def login(client, name, password='Demo123!', **headers):
    return client.post('/api/v1/auth/login', json={'login': name, 'password': password},
                       headers={'User-Agent': CHROME_WINDOWS, 'X-Real-IP': '192.168.252.1', **headers})


def alerts():
    with SessionLocal() as db:
        return list(db.scalars(select(NotificationOutbox).where(NotificationOutbox.type == 'LOGIN_ALERT')
                               .order_by(NotificationOutbox.next_attempt_at, NotificationOutbox.id)))


def test_every_successful_login_queues_one_alert_and_failures_queue_none(proxied):
    assert login(proxied, 'student01', 'wrong-password').status_code == 401
    assert login(proxied, 'nobody-here').status_code == 401
    assert alerts() == []  # failed logins never send mail

    response = login(proxied, 'student05', **{'Sec-CH-UA-Platform-Version': '"15.0.0"'})
    assert response.status_code == 200
    token_hash = hashlib.sha256(response.cookies[COOKIE_NAME].encode()).hexdigest()
    [row] = alerts()
    assert row.term_id is None and row.recipient_user_id == response.json()['id'] and row.status == 'PENDING'
    assert row.event_key == f'login-alert:{token_hash}'
    p = row.payload
    assert (p['device'], p['os'], p['browser'], p['device_type']) == ('Windows 11 · Chrome 131', 'Windows 11',
                                                                      'Chrome 131', 'desktop')
    assert (p['ip'], p['is_private_ip'], p['network']) == ('192.168.252.1', True, '區域網路')
    assert p['login'] == 'student05' and p['display_name'] and p['logged_in_at'] and p['user_agent'] == CHROME_WINDOWS
    assert response.cookies[COOKIE_NAME] not in json.dumps(p)

    # Students, teachers and admins each get their own alert; every session has its own event key.
    for name in ('teacher01', 'admin'):
        assert login(proxied, name).status_code == 200
    # The same account from another IP is a new alert.
    assert login(proxied, 'student05', **{'X-Real-IP': '192.168.252.20'}).status_code == 200
    rows = alerts()
    with SessionLocal() as db:
        sessions = set(db.scalars(select(AuthSession.token_hash)))
        logins = {u.id: u.login for u in db.scalars(select(User))}
    assert [logins[r.recipient_user_id] for r in rows] == ['student05', 'teacher01', 'admin', 'student05']
    assert {r.event_key.removeprefix('login-alert:') for r in rows} <= sessions and len({r.event_key for r in rows}) == 4
    # The same session can never queue a second alert.
    with pytest.raises(IntegrityError), SessionLocal.begin() as db:
        db.add(NotificationOutbox(event_key=rows[0].event_key, recipient_user_id=rows[0].recipient_user_id,
                                  type='LOGIN_ALERT', payload={}))


def test_repeated_logins_cannot_flood_the_inbox(proxied, monkeypatch):
    # The same device and IP again within ten minutes: still signed in, no second alert.
    for _ in range(3):
        assert login(proxied, 'student01').status_code == 200
    assert len(alerts()) == 1
    # Ten minutes later the same device alerts again.
    from app.services import registration
    with SessionLocal() as db:
        later = registration.now(db) + login_alert.timedelta(minutes=11)
    monkeypatch.setattr(registration, 'now', lambda db: later)
    assert login(proxied, 'student01').status_code == 200
    assert len(alerts()) == 2
    # Changing the IP each time cannot get past the hourly limit of the account.
    for n in range(20):
        assert login(proxied, 'student01', **{'X-Real-IP': f'10.0.0.{n + 1}'}).status_code == 200
    assert len(alerts()) == login_alert.HOURLY_LIMIT
    # Other accounts are not affected.
    assert login(proxied, 'student02').status_code == 200
    assert len(alerts()) == login_alert.HOURLY_LIMIT + 1


def test_a_broken_alert_never_blocks_the_login(proxied, monkeypatch, caplog):
    def broken(*args):
        raise RuntimeError('parser bug')
    monkeypatch.setattr(login_alert, 'parse_user_agent', broken)
    response = login(proxied, 'student01')
    assert response.status_code == 200 and response.cookies.get(COOKIE_NAME)
    assert alerts() == [] and 'login alert not queued' in caplog.text
    assert proxied.get('/api/v1/auth/me').json()['login'] == 'student01'


def test_requests_through_docker_from_the_host_are_labelled(monkeypatch):
    monkeypatch.setattr(login_alert, '_gateway', [login_alert.ipaddress.IPv4Address('172.18.0.1')])
    assert login_alert.network_label(login_alert.parse_ip('172.18.0.1')) == '本機（Docker 主機）'
    assert login_alert.network_label(login_alert.parse_ip('192.168.252.1')) == '區域網路'


def test_forged_header_straight_to_the_api_is_ignored(monkeypatch, trusted):
    monkeypatch.setattr(settings, 'login_alert_enabled', True)
    trusted('frontend,https')
    monkeypatch.setattr(login_alert.socket, 'getaddrinfo', lambda host, port: [(2, 1, 6, '', ('172.18.0.5', 0))]
                        if host == 'frontend' else (_ for _ in ()).throw(OSError(host)))
    with TestClient(with_peer(app, '172.18.0.1')) as direct:  # the Docker gateway, not the frontend container
        assert login(direct, 'student01', **{'X-Real-IP': '203.0.113.9'}).status_code == 200
    assert alerts()[0].payload['ip'] == '172.18.0.1'


def test_disabled_login_alerts_send_nothing(proxied, monkeypatch):
    monkeypatch.setattr(settings, 'login_alert_enabled', False)
    assert login(proxied, 'student01').status_code == 200
    assert alerts() == []


def gmail_settings(monkeypatch):
    monkeypatch.setattr(settings, 'gmail_transport', 'api')
    monkeypatch.setattr(settings, 'gmail_client_id', 'client-id.apps.googleusercontent.com')
    monkeypatch.setattr(settings, 'gmail_client_secret', type(settings.gmail_client_secret)('test-secret'))
    monkeypatch.setattr(settings, 'gmail_refresh_token', type(settings.gmail_refresh_token)('test-refresh'))
    monkeypatch.setattr(settings, 'gmail_sender', 'CourseFlow <courseflow.test@gmail.com>')
    monkeypatch.setattr(settings, 'demo_inbox', '')
    gmail.clear_token_cache()


def test_worker_sends_the_alert_through_gmail_with_retry(proxied, monkeypatch):
    response = login(proxied, 'student05', **{'Sec-CH-UA-Platform-Version': '"15.0.0"'})
    gmail_settings(monkeypatch)
    sent, failures = [], [1]

    def handler(request):
        if request.url.host == 'oauth2.googleapis.com':
            return httpx.Response(200, json={'access_token': 'test-access', 'expires_in': 3600, 'scope': gmail.SEND_SCOPE})
        if failures:
            failures.pop()
            return httpx.Response(503)
        raw = json.loads(request.content)['raw']
        sent.append(email.message_from_bytes(base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)), policy=policy.default))
        return httpx.Response(200, json={'id': 'gmail-login-1'})
    mock = httpx.MockTransport(handler)
    monkeypatch.setattr(worker, 'send_message', lambda message, **_: gmail.send_message(message, transport=mock))

    # A temporary Gmail failure follows the usual retry rule.
    assert worker.process_one()
    [row] = alerts()
    assert (row.status, row.attempt_count, row.last_error) == ('PENDING', 1, 'GMAIL_UNAVAILABLE')
    with SessionLocal.begin() as db:
        db.execute(update(NotificationOutbox).where(NotificationOutbox.id == row.id)
                   .values(next_attempt_at=text('now()')))
    assert worker.process_one()
    [row] = alerts()
    assert (row.status, row.provider_message_id) == ('SENT', 'gmail-login-1')

    [message] = sent
    # Demo accounts use @example.test, so the mail goes to the sender's own Gmail as a plus alias.
    assert message['To'] == 'courseflow.test+student05@gmail.com'
    assert message['Subject'] == 'CourseFlow 登入通知：Windows 11 · Chrome 131'
    body = message.get_body(('plain',)).get_content()
    with SessionLocal() as db:
        name = db.scalar(select(User.display_name).where(User.login == 'student05'))
    assert f'您好，{name}：' in body and '您的 CourseFlow 帳號（student05）剛剛登入。' in body
    assert '裝置：Windows 11 · Chrome 131（桌機）' in body and 'IP 位址：192.168.252.1（區域網路）' in body
    assert '（臺北時間）' in body and '請立即通知系統管理員重設密碼' in body
    assert 'User-Agent' not in body and '瀏覽器識別字串' not in body  # only shown for unknown devices
    token = response.cookies[COOKIE_NAME]
    assert token not in message.as_string() and hashlib.sha256(token.encode()).hexdigest() not in message.as_string()
    assert 'http' not in body  # no link that could sign anyone in


def test_unknown_device_shows_the_raw_user_agent():
    job = {'id': 'x', 'email': 'student01@student.courseflow.dev', 'type': 'LOGIN_ALERT',
           'payload': {'device': '未知裝置', 'device_type': '', 'ip': '8.8.8.8', 'network': '', 'login': 'student01',
                       'display_name': '示範同學 01', 'logged_in_at': '2026-12-11T06:30:00+00:00',
                       'user_agent': 'curl/8.5.0'}}
    body = worker.build_message(job).get_body(('plain',)).get_content()
    assert '時間：2026/12/11 14:30（臺北時間）' in body and '裝置：未知裝置\n' in body
    assert 'IP 位址：8.8.8.8\n' in body and '瀏覽器識別字串：curl/8.5.0' in body


def test_admin_lists_login_alerts_apart_from_term_notices_and_can_retry(proxied):
    assert login(proxied, 'student01').status_code == 200
    [row] = alerts()
    with SessionLocal.begin() as db:
        db.execute(update(NotificationOutbox).where(NotificationOutbox.id == row.id)
                   .values(status='FAILED', attempt_count=1, last_error='GMAIL_AUTH_FAILED'))
    assert proxied.get('/api/v1/admin/notifications').status_code == 403  # a student session
    assert login(proxied, 'admin').status_code == 200
    items = proxied.get('/api/v1/admin/notifications').json()['items']
    assert {(i['type'], i['status']) for i in items} == {('LOGIN_ALERT', 'FAILED'), ('LOGIN_ALERT', 'PENDING')}
    failed = next(i for i in items if i['status'] == 'FAILED')
    assert failed['recipient_login'] == 'student01'
    assert failed['detail'] == 'Windows 10/11 · Chrome 131 · 192.168.252.1（區域網路）'
    term_items = proxied.get(f'/api/v1/admin/terms/{uid("term/main")}/notifications').json()['items']
    assert all(i['type'] != 'LOGIN_ALERT' for i in term_items)

    manage.retry_failed('GMAIL_AUTH_FAILED')
    with SessionLocal() as db:
        again = db.get(NotificationOutbox, row.id)
    assert (again.status, again.attempt_count, again.last_error) == ('PENDING', 0, None)


def test_password_guessing_is_refused_before_the_password_is_checked(proxied, monkeypatch):
    from app.services import login_throttle
    clock = [1000.0]
    monkeypatch.setattr(login_throttle, '_clock', lambda: clock[0])
    for _ in range(login_throttle.ACCOUNT_LIMIT):
        assert login(proxied, 'student01', 'wrong-password').json()['code'] == 'INVALID_CREDENTIALS'
    # The eleventh try is refused, even with the right password, without verifying it.
    hasher, verified = auth.hasher, []
    monkeypatch.setattr(auth, 'hasher', SimpleNamespace(verify=lambda *args: verified.append(args) or True))
    blocked = login(proxied, 'student01')
    assert blocked.status_code == 429 and blocked.json()['code'] == 'LOGIN_RATE_LIMITED'
    assert blocked.json()['details']['retry_after_seconds'] == 15 * 60 and '15 分鐘' in blocked.json()['message']
    assert verified == [] and alerts() == []
    monkeypatch.setattr(auth, 'hasher', hasher)
    # Other accounts and the same account from another IP are not blocked.
    assert login(proxied, 'student02').status_code == 200
    assert login(proxied, 'student01', **{'X-Real-IP': '192.168.252.30'}).status_code == 200
    # Once the oldest failure is 15 minutes old the account can sign in, and success clears its count.
    clock[0] += 15 * 60
    assert login(proxied, 'student01').status_code == 200
    assert login(proxied, 'student01', 'wrong-password').status_code == 401
    assert login(proxied, 'student01').status_code == 200


def test_one_address_guessing_many_accounts_is_limited(proxied, monkeypatch):
    from app.services import login_throttle
    monkeypatch.setattr(login_throttle, 'ADDRESS_LIMIT', 5)
    for n in range(5):
        assert login(proxied, f'nobody{n}', 'wrong-password').status_code == 401
    assert login(proxied, 'student03').status_code == 429
    # Another address is unaffected.
    assert login(proxied, 'student03', **{'X-Real-IP': '192.168.252.31'}).status_code == 200
