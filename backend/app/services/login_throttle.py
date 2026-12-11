"""Failed sign-in limits: password guessing is refused before the password is even checked.

Each failed sign-in is counted twice, for the account from that IP and for the IP on its own.
Within a 15-minute window, 10 failures for one account from one IP, or 100 failures from one IP,
block further sign-ins from there until the oldest failure leaves the window. A successful
sign-in clears its account's count. The counts live in the API process (the deployment runs one
uvicorn process), so a restart clears them; nothing is written to the database.
"""
# 【檔案用途】登入失敗次數限制（防止猜密碼）。同一帳號從同一 IP 15 分鐘內失敗 10 次，或同一 IP 失敗 100 次，
#   就暫時拒絕登入（429 LOGIN_RATE_LIMITED），連密碼都不驗證，也不耗用 Argon2 運算。登入成功會清除該帳號的次數。
# 【呼叫者】api/auth.py 的 auth_login()；真實 IP 由 login_alert.client_ip() 取得（只信任 Nginx 代理）。

import math
import threading
import time
from collections import deque

from ..core.errors import DomainError
from .login_alert import client_ip

WINDOW_SECONDS = 15 * 60
ACCOUNT_LIMIT = 10   # 同一帳號、同一 IP
ADDRESS_LIMIT = 100  # 同一 IP 的所有帳號（同一個 NAT 後面可能有很多學生，所以放寬）
SWEEP_SIZE = 10_000

_lock = threading.Lock()
_clock = time.monotonic
_failures: dict[tuple, deque] = {}


def _recent(key, at):
    """Failures for one key still inside the window (older ones are dropped)."""
    times = _failures.get(key)
    if times is None:
        return None
    while times and times[0] <= at - WINDOW_SECONDS:
        times.popleft()
    if not times:
        del _failures[key]
        return None
    return times


def keys(login_name, request):
    address = client_ip(request) or 'unknown'
    return ('account', login_name.strip().lower(), address), ('address', address)


# 登入前檢查：任一計數已達上限就回 429，並告知幾分鐘後可以再試。
def check(login_name, request):
    account, address = keys(login_name, request)
    at = _clock()
    with _lock:
        waits = [times[0] + WINDOW_SECONDS - at for key, limit in ((account, ACCOUNT_LIMIT), (address, ADDRESS_LIMIT))
                 if (times := _recent(key, at)) is not None and len(times) >= limit]
    if waits:
        seconds = max(1, math.ceil(max(waits)))
        raise DomainError(429, 'LOGIN_RATE_LIMITED',
                          f'登入失敗次數過多，請 {math.ceil(seconds / 60)} 分鐘後再試。',
                          {'retry_after_seconds': seconds})
    return account, address


# 帳號或密碼錯誤：兩個計數各加一次。
def failed(counted):
    at = _clock()
    with _lock:
        if len(_failures) > SWEEP_SIZE:  # 很多不同帳號名稱時，順便清掉已過期的計數，記憶體不會一直增加
            for key in list(_failures):
                _recent(key, at)
        for key in counted:
            _recent(key, at)
            _failures.setdefault(key, deque()).append(at)


# 登入成功：清除這個帳號（同一 IP）的失敗次數；IP 的總次數保留，避免輪流猜不同帳號。
def succeeded(counted):
    with _lock:
        _failures.pop(counted[0], None)


def reset():
    """Forget every count (tests)."""
    with _lock:
        _failures.clear()
