"""Sign-in routes: login, current user and logout (HttpOnly session cookie)."""
# 【檔案用途】登入相關 API：登入、目前使用者、登出（Session 存在 HttpOnly Cookie）。
# 【實際邏輯】core/auth.py

import hashlib

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from ..core.auth import COOKIE_NAME, current_user, login
from ..core.config import settings
from ..core.db import get_db
from ..core.errors import DomainError
from ..core.models import AuthSession
from ..core.schemas import StrictModel
from ..services import login_throttle, registration as reg
from ..services.login_alert import queue_login_alert
from .common import prefix

router = APIRouter()


# 登入輸入：帳號、密碼。
class LoginInput(StrictModel):
    login: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=200)


# POST /auth/login：驗證帳密，成功後設定 Session Cookie，並在同一交易排入登入通知信（失敗不寄）。
#   失敗次數過多時先回 429（login_throttle），不再驗證密碼。
@router.post(prefix + '/auth/login')
def auth_login(body: LoginInput, request: Request, response: Response, db=Depends(get_db)):
    counted = login_throttle.check(body.login, request)
    try:
        with db.begin():
            token, user = login(db, body.login, body.password)
            # 只寫一筆 Outbox，信由 Worker 另外寄出，登入不必等寄信。
            queue_login_alert(db, user, hashlib.sha256(token.encode()).hexdigest(), request, reg.now(db))
    except DomainError as error:
        if error.code == 'INVALID_CREDENTIALS':
            login_throttle.failed(counted)
        raise
    login_throttle.succeeded(counted)
    response.set_cookie(COOKIE_NAME, token, max_age=settings.session_hours * 3600, httponly=True,
                        secure=settings.cookie_secure, samesite='lax', path='/')
    return user


# GET /auth/me：回傳目前登入者（前端用來判斷顯示哪些頁面）。
@router.get(prefix + '/auth/me')
def auth_me(user=Depends(current_user)):
    return user


# POST /auth/logout：撤銷 Session 並清除 Cookie。
@router.post(prefix + '/auth/logout', status_code=204)
def auth_logout(request: Request, response: Response, user=Depends(current_user), db=Depends(get_db)):
    with db.begin():
        session = db.get(AuthSession, hashlib.sha256(request.cookies[COOKIE_NAME].encode()).hexdigest())
        session.revoked_at = reg.now(db)
    response.delete_cookie(COOKIE_NAME, path='/', httponly=True, samesite='lax', secure=settings.cookie_secure)
