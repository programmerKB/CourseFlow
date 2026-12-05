"""Request middleware and error handlers shared by every route.

* ``request_context``: assigns a request ID, rejects cross-site writes, adds security headers
  and logs one JSON line per request.
* The exception handlers turn errors into the ``{code, message, request_id}`` JSON body.
"""
# 【檔案用途】每個請求都會經過的共用處理：Request ID、同源檢查（防 CSRF）、安全標頭，
#   以及把各種錯誤轉成統一的 JSON 格式（code、message、request_id、details）。

import logging
import time
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException

from ..core.config import normalize_origin, settings
from ..core.errors import DomainError

log = logging.getLogger('courses')
LAN_NETWORKS = tuple(ip_network(cidr) for cidr in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


# 區網連線時，判斷請求來源是否就是本機網站本身（允許用 IP 連線）。
def matches_local_origin(request, origin):
    host = request.headers.get('host')
    if not host:
        return False
    scheme = request.url.scheme
    if origin.startswith('https://') and request.headers.get('sec-fetch-site') == 'same-origin':
        # A browser can confirm the frontend's HTTPS origin when TLS ends at Nginx.
        scheme = 'https'
    try:
        target_origin = normalize_origin(f'{scheme}://{host}')
        if origin != target_origin:
            return False
        hostname = urlsplit(target_origin).hostname
        if hostname == 'localhost':
            return True
        address = ip_address(hostname)
    except ValueError:
        return False
    return address.is_loopback or any(address in network for network in LAN_NETWORKS)


# 每個請求：產生 Request ID、檢查同源、加上安全標頭、記錄耗時。
async def request_context(request, call_next):
    request.state.request_id = str(uuid4())
    begin = time.monotonic()
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        origin = request.headers.get('origin')
        if (request.headers.get('sec-fetch-site') == 'cross-site' or
                origin is not None and origin not in settings.browser_origins and not matches_local_origin(request, origin)):
            return JSONResponse(status_code=403, content={'code': 'ORIGIN_FORBIDDEN', 'message': '請由同源網站送出請求。', 'request_id': request.state.request_id})
    response = await call_next(request)
    response.headers['X-Request-ID'] = request.state.request_id
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Cache-Control'] = 'no-store'
    log.info(__import__('json').dumps({'request_id': request.state.request_id, 'method': request.method, 'path': request.url.path,
                                     'status': response.status_code, 'elapsed_ms': round((time.monotonic() - begin) * 1000, 2)}))
    return response


# DomainError（業務錯誤）→ 對應的 HTTP 狀態碼與 JSON。
async def domain_error(request, exc):
    body = {'code': exc.code, 'message': exc.message, 'request_id': request.state.request_id}
    if exc.details is not None:
        body['details'] = exc.details
    return JSONResponse(status_code=exc.status, content=jsonable_encoder(body))


# 輸入格式錯誤 → 422 VALIDATION_ERROR，列出有問題的欄位。
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={'code': 'VALIDATION_ERROR', 'message': '輸入欄位格式不正確。',
        'request_id': request.state.request_id, 'details': [{'field': '.'.join(str(x) for x in e['loc']), 'message': e['msg']} for e in exc.errors()]})


# 資料庫約束擋下（例如重複、超過 18 學分）→ 409 DATA_CONFLICT。
async def integrity_error(request, exc):
    log.error('database_constraint request_id=%s class=%s', request.state.request_id, type(exc.orig).__name__)
    return JSONResponse(status_code=409, content={'code': 'DATA_CONFLICT', 'message': '資料狀態已改變，請重新查詢。', 'request_id': request.state.request_id})


# 其他 HTTP 錯誤（例如 404 路徑不存在）。
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={'code': 'HTTP_ERROR', 'message': str(exc.detail),
                        'request_id': request.state.request_id})


# 未預期的錯誤 → 500，只記錄錯誤類別，不洩漏細節。
async def unexpected_error(request, exc):
    log.error('unexpected_error request_id=%s error_class=%s', request.state.request_id, type(exc).__name__)
    return JSONResponse(status_code=500, content={'code': 'INTERNAL_ERROR', 'message': '系統暫時無法完成此操作，請稍後重試。',
                        'request_id': request.state.request_id})


# 把上面的中介層與錯誤處理註冊到 FastAPI 應用程式。
def install(app):
    """Register the middleware and the exception handlers on the application."""
    app.middleware('http')(request_context)
    app.exception_handler(DomainError)(domain_error)
    app.exception_handler(RequestValidationError)(validation_error)
    app.exception_handler(IntegrityError)(integrity_error)
    app.exception_handler(HTTPException)(http_error)
    app.exception_handler(Exception)(unexpected_error)
