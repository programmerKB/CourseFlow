# 【檔案用途】登入與權限。
# 【對應老師需求】T-12 學生與教師權限分開（student_user / instructor_user / admin_user）。
# 【做法】密碼以 Argon2id 雜湊；登入後發給隨機 Session，存在 HttpOnly Cookie（JavaScript 讀不到），登出即撤銷。

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import Depends, Request
from sqlalchemy import select

from .config import settings
from .db import SessionLocal
from .errors import DomainError

hasher = PasswordHasher()
COOKIE_NAME = 'course_session'
# 帳號不存在時也驗證一次假的雜湊，讓回應時間和「密碼錯誤」一樣，無法從時間差猜出哪些帳號存在。
_dummy_hash = None


def dummy_hash():
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hasher.hash(secrets.token_urlsafe(16))
    return _dummy_hash


# 用 Argon2id 計算密碼雜湊（資料庫不存明碼）。
def hash_password(password):
    return hasher.hash(password)


# 目前使用者的基本資料（帳號、角色、姓名、學生 / 教師 ID）。
def user_dict(user, student=None, instructor=None):
    return {'id': user.id, 'login': user.login, 'role': user.role,
            'display_name': user.display_name, 'student_id': student.id if student else None,
            'instructor_id': instructor.id if instructor else None}


# 依角色只讀取自己的身分資料：學生讀學生表、教師讀教師表。
def linked_identity(db, user):
    """Each role reads only its own profile: a student row or an instructor row."""
    from .models import Student, Instructor
    student = db.scalar(select(Student).where(Student.user_id == user.id)) if user.role == 'STUDENT' else None
    instructor = db.scalar(select(Instructor).where(Instructor.user_id == user.id)) if user.role == 'INSTRUCTOR' else None
    return user_dict(user, student, instructor)


# 驗證帳號密碼，成功就建立新的 Session 並回傳 token。
def login(db, login_name, password):
    from .models import User, AuthSession
    user = db.scalar(select(User).where(User.login == login_name.strip().lower(), User.is_active.is_(True)))
    try:
        valid = hasher.verify(user.password_hash if user is not None else dummy_hash(), password) and user is not None
    except (VerificationError, InvalidHashError):
        valid = False
    if not valid:
        raise DomainError(401, 'INVALID_CREDENTIALS', '帳號或密碼不正確。')
    token = secrets.token_urlsafe(48)
    db.add(AuthSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id,
                       expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.session_hours)))
    return token, linked_identity(db, user)


# 從 Cookie 找出目前登入的使用者；沒登入或 Session 過期回 401。
def current_user(request: Request):
    from .models import User, AuthSession
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise DomainError(401, 'AUTH_REQUIRED', '請先登入。')
    with SessionLocal() as db:
        session = db.get(AuthSession, hashlib.sha256(token.encode()).hexdigest())
        if not session or session.revoked_at or session.expires_at <= datetime.now(timezone.utc):
            raise DomainError(401, 'SESSION_EXPIRED', '登入已過期，請重新登入。')
        user = db.get(User, session.user_id)
        if not user or not user.is_active:
            raise DomainError(401, 'AUTH_REQUIRED', '帳號已停用。')
        return linked_identity(db, user)


# 權限檢查：限學生使用，否則回 403。
def student_user(user=Depends(current_user)):
    if user['role'] != 'STUDENT' or not user['student_id']:
        raise DomainError(403, 'STUDENT_REQUIRED', '此操作限學生使用。')
    return user


# 權限檢查：限授課教師使用，否則回 403。
def instructor_user(user=Depends(current_user)):
    if user['role'] != 'INSTRUCTOR' or not user['instructor_id']:
        raise DomainError(403, 'INSTRUCTOR_REQUIRED', '此操作限授課教師使用。')
    return user


# 權限檢查：限教務管理員使用，否則回 403。
def admin_user(user=Depends(current_user)):
    if user['role'] != 'ADMIN':
        raise DomainError(403, 'ADMIN_REQUIRED', '此操作限教務管理員使用。')
    return user
