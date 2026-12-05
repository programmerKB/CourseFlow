"""Sign-in routes: login, current user and logout (HttpOnly session cookie)."""
# 【檔案用途】登入相關 API：登入、目前使用者、登出（Session 存在 HttpOnly Cookie）。
# 【實際邏輯】core/auth.py

import hashlib

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from ..core.auth import COOKIE_NAME, current_user, login
from ..core.config import settings
from ..core.db import get_db
from ..core.models import AuthSession
from ..core.schemas import StrictModel
from ..services import registration as reg
from .common import prefix

router = APIRouter()


# 登入輸入：帳號、密碼。
class LoginInput(StrictModel):
    login: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=200)


# POST /auth/login：驗證帳密，成功後設定 Session Cookie。
@router.post(prefix + '/auth/login')
def auth_login(body: LoginInput, response: Response, db=Depends(get_db)):
    with db.begin():
        token, user = login(db, body.login, body.password)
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
