"""Health checks: process liveness and database readiness."""
# 【檔案用途】健康檢查：Docker 與部署腳本用來確認 API 是否正常。

from fastapi import APIRouter, Depends
from sqlalchemy import text

from ..core.db import get_db
from ..core.errors import DomainError
from .common import prefix

router = APIRouter()


# GET /health/live：程式有在執行就回 ok。
@router.get('/health/live')
@router.get(prefix + '/health/live')
def live():
    return {'status': 'ok'}


# GET /health/ready：能連上資料庫才回 ok（部署時等它成功才算啟動完成）。
@router.get('/health/ready')
@router.get(prefix + '/health/ready')
def ready(db=Depends(get_db)):
    try:
        db.execute(text('SELECT 1'))
        return {'status': 'ready'}
    except Exception:
        raise DomainError(503, 'DATABASE_UNAVAILABLE', '資料庫尚未就緒。')
