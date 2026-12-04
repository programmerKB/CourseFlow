"""Sign-in routes: login, current user and logout (HttpOnly session cookie)."""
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


class LoginInput(StrictModel):
    login: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=200)


@router.post(prefix + '/auth/login')
def auth_login(body: LoginInput, response: Response, db=Depends(get_db)):
    with db.begin():
        token, user = login(db, body.login, body.password)
    response.set_cookie(COOKIE_NAME, token, max_age=settings.session_hours * 3600, httponly=True,
                        secure=settings.cookie_secure, samesite='lax', path='/')
    return user


@router.get(prefix + '/auth/me')
def auth_me(user=Depends(current_user)):
    return user


@router.post(prefix + '/auth/logout', status_code=204)
def auth_logout(request: Request, response: Response, user=Depends(current_user), db=Depends(get_db)):
    with db.begin():
        session = db.get(AuthSession, hashlib.sha256(request.cookies[COOKIE_NAME].encode()).hexdigest())
        session.revoked_at = reg.now(db)
    response.delete_cookie(COOKIE_NAME, path='/', httponly=True, samesite='lax', secure=settings.cookie_secure)
