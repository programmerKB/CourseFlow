"""Instructor routes (/instructor): own sections, class roster and grades."""
# 【檔案用途】授課教師 API（/instructor，限 INSTRUCTOR 角色）。
# 【對應老師需求】T-06 查詢學生名單、T-07 登錄 / 修改成績、T-12 權限分開。實際邏輯在 services/instructor.py。

from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import Field

from ..core.auth import instructor_user
from ..core.db import get_db
from ..core.schemas import StrictModel, UUIDStr
from ..services import instructor as teaching
from .common import prefix

router = APIRouter()


# 成績輸入：0–100 的分數。
class GradeInput(StrictModel):
    score: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2, description='0–100，最多兩位小數。')


# GET /instructor/terms/{id}/sections：該學期所有班別（自己授課的排在前面，is_mine 標示）。
@router.get(prefix + '/instructor/terms/{term_id}/sections')
def instructor_sections(term_id: UUIDStr, user=Depends(instructor_user), db=Depends(get_db)):
    return teaching.teaching_sections(db, user['instructor_id'], term_id)


# GET …/sections/{id}/roster：任何班別已選上學生的名單與成績（can_grade 表示能否改成績）。
@router.get(prefix + '/instructor/terms/{term_id}/sections/{section_id}/roster')
def instructor_roster(term_id: UUIDStr, section_id: UUIDStr, user=Depends(instructor_user), db=Depends(get_db)):
    return teaching.roster(db, user['instructor_id'], term_id, section_id)


# PUT …/roster/{enrollment}/grade：新增或修改一位學生的成績（只限自己授課的班，否則 403）。
@router.put(prefix + '/instructor/terms/{term_id}/sections/{section_id}/roster/{enrollment_id}/grade')
def instructor_grade(term_id: UUIDStr, section_id: UUIDStr, enrollment_id: UUIDStr, body: GradeInput,
                     user=Depends(instructor_user), db=Depends(get_db)):
    with db.begin():
        return teaching.set_grade(db, user, term_id, section_id, enrollment_id, body.score)


# PUT …/applications/{application}/grade：還沒分發的初選登記學生也可先登錄成績（只限自己授課的班）；
# 分發錄取時成績轉為正式選課的成績。
@router.put(prefix + '/instructor/terms/{term_id}/sections/{section_id}/applications/{application_id}/grade')
def instructor_pending_grade(term_id: UUIDStr, section_id: UUIDStr, application_id: UUIDStr, body: GradeInput,
                             user=Depends(instructor_user), db=Depends(get_db)):
    with db.begin():
        return teaching.set_pending_grade(db, user, term_id, section_id, application_id, body.score)
