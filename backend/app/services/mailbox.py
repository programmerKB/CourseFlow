"""Where a notice can actually be delivered.

Seeded demo accounts use reserved test domains (RFC 2606 / RFC 6761, e.g. student01@example.test).
Sending to them through the Gmail API or a real SMTP server only bounces back to the sender, so their
notices go to the demo inbox instead: DEMO_INBOX, or the sender's own address when it is empty. On
Gmail each account gets a plus alias (you+student01@gmail.com) in the same inbox. A local Mailpit
preview accepts every address unchanged. Addresses set with ``manage set-email`` are never changed.
"""
# 【檔案用途】決定通知信實際寄到哪裡：種子資料的 @example.test 信箱寄出只會退信，改寄到展示信箱
#   （DEMO_INBOX，空白時用寄件人自己的 Gmail，例如 you+student03@gmail.com）；真實信箱照原樣寄送。
# 【呼叫者】worker.py（寄信前決定收件人）、services/registration.py（「寄送課表」回應 deliverable）

import re
from email.utils import parseaddr

from ..core.config import settings

RESERVED_DOMAIN = re.compile(r'(^|\.)(test|example|invalid|localhost)$|^example\.(com|net|org)$')
# 本機預覽用的 Mailpit 會收下任何地址，寄到這些主機時照常寄送。
LOCAL_SMTP_HOSTS = {'mailpit', 'localhost', '127.0.0.1', '::1'}
PLUS_ALIAS_DOMAINS = {'gmail.com', 'googlemail.com'}


# 信箱網域是否為測試保留網域，或格式不完整（寄出一定退信）。
def reserved(address):
    _, at, domain = (address or '').rpartition('@')
    domain = domain.strip().lower().rstrip('.')
    return not (at and domain) or bool(RESERVED_DOMAIN.search(domain))


# 寄到真實郵件服務（Gmail API 或非本機的 SMTP）時，保留網域的信箱一定退信。
def undeliverable(address):
    if settings.gmail_transport != 'api' and settings.smtp_host.strip().lower() in LOCAL_SMTP_HOSTS:
        return False
    return reserved(address)


# 展示信箱：DEMO_INBOX，空白時使用寄件人（Gmail API 的 GMAIL_SENDER 或 SMTP 的寄件帳號）。
def demo_inbox():
    source = settings.demo_inbox or (settings.gmail_sender if settings.gmail_transport == 'api'
                                     else settings.smtp_from or settings.smtp_user)
    address = parseaddr(source or '')[1].strip()
    return '' if reserved(address) else address


# 實際收件人：真實信箱照原樣；示範帳號改寄展示信箱（Gmail 用 +帳號 別名）；都沒有時回 None（不寄）。
def recipient(address):
    if not undeliverable(address):
        return address
    inbox = demo_inbox()
    if not inbox:
        return None
    local, _, domain = inbox.rpartition('@')
    tag = re.sub(r'[^a-z0-9._-]', '', (address or '').rpartition('@')[0].lower())[:40].strip('.')
    if tag and domain.lower() in PLUS_ALIAS_DOMAINS:
        return f'{local.split("+")[0]}+{tag}@{domain}'
    return inbox
