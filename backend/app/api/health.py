"""Health checks: process liveness and database readiness."""
from fastapi import APIRouter, Depends
from sqlalchemy import text

from ..core.db import get_db
from ..core.errors import DomainError
from .common import prefix

router = APIRouter()


@router.get('/health/live')
@router.get(prefix + '/health/live')
def live():
    return {'status': 'ok'}


@router.get('/health/ready')
@router.get(prefix + '/health/ready')
def ready(db=Depends(get_db)):
    try:
        db.execute(text('SELECT 1'))
        return {'status': 'ready'}
    except Exception:
        raise DomainError(503, 'DATABASE_UNAVAILABLE', '資料庫尚未就緒。')
