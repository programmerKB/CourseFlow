"""Public catalog routes (no sign-in): terms, schools, departments, topics and sections."""
# 【檔案用途】公開查課 API（不用登入）：學期、學校、系所、主題、班別列表與詳情。

from fastapi import APIRouter, Depends, Query
from ..core.db import get_db
from ..core.schemas import UUIDStr
from ..services import catalog as catalog_service
from ..services import registration as reg
from .common import prefix

router = APIRouter()


# GET /terms：已公開的學期。
@router.get(prefix + '/terms')
def terms(db=Depends(get_db)):
    return catalog_service.list_terms(db)


# GET /departments：系所清單。
@router.get(prefix + '/departments')
def departments(db=Depends(get_db)):
    return catalog_service.list_departments(db)


# GET /schools：學校與其系所（課程查詢的篩選選項）。
@router.get(prefix + '/schools')
def schools(db=Depends(get_db)):
    return catalog_service.list_schools(db)


# GET /topics：課程主題清單。
@router.get(prefix + '/topics')
def topics(db=Depends(get_db)):
    return catalog_service.list_topics(db)


# GET /terms/{id}/registration：學期目前的選課階段與時段。
@router.get(prefix + '/terms/{term_id}/registration')
def registration(term_id: UUIDStr, db=Depends(get_db)):
    return reg.registration_status(db, catalog_service.get_term(db, term_id))


# GET /terms/{id}/sections：班別列表（關鍵字、系所、教師、星期、學校、主題篩選 + 分頁）。
@router.get(prefix + '/terms/{term_id}/sections')
def sections(term_id: UUIDStr, q: str | None = Query(None, max_length=100), department_id: UUIDStr | None = None,
             instructor: str | None = Query(None, max_length=100), weekday: int | None = Query(None, ge=1, le=7),
             school_code: str | None = Query(None, max_length=16), topic_code: str | None = Query(None, max_length=64),
             page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=50), db=Depends(get_db)):
    return catalog_service.list_sections(db, term_id, q, department_id, instructor, weekday, page, page_size,
                                         school_code=school_code, topic_code=topic_code)


# GET /terms/{id}/sections/{id}：單一班別詳情。
@router.get(prefix + '/terms/{term_id}/sections/{section_id}')
def section_detail(term_id: UUIDStr, section_id: UUIDStr, db=Depends(get_db)):
    return catalog_service.section_detail(db, term_id, section_id)
