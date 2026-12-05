"""Signed-in student routes (/me): initial applications, add/drop, plan confirmation and timetable."""
# 【檔案用途】學生 API（/me，限學生登入）：初選登記、加退選、確認試排、課表與寄送課表。
# 【對應老師需求】T-02 網頁加退選；規則在 services/registration.py，與 Agent 共用。

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import Field, model_validator

from ..core.auth import student_user
from ..core.db import get_db
from ..core.schemas import StrictModel, UUIDStr
from ..services import registration as reg
from .common import RequestKey, prefix

router = APIRouter()


# PUT /me/terms/{id}/applications/{section}：初選登記一個班別。
@router.put(prefix + '/me/terms/{term_id}/applications/{section_id}')
def application_add(term_id: UUIDStr, section_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        return reg.apply(db, user['student_id'], term_id, section_id, user['id'])


# DELETE …/applications/{section}：取消初選登記。
@router.delete(prefix + '/me/terms/{term_id}/applications/{section_id}', status_code=204)
def application_cancel(term_id: UUIDStr, section_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        reg.cancel_application(db, user['student_id'], term_id, section_id, user['id'])


# GET …/applications：我的初選登記與分發結果。
@router.get(prefix + '/me/terms/{term_id}/applications')
def application_list(term_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    return reg.applications(db, user['student_id'], term_id)


# 加選輸入：班別 ID。
class EnrollmentInput(StrictModel):
    section_id: UUIDStr


# 確認試排草案的輸入：要送出的 1–5 個班別。
class PlanConfirmInput(StrictModel):
    section_ids: list[UUIDStr] = Field(min_length=1, max_length=5)

    # 班別不能重複。
    @model_validator(mode='after')
    def distinct_sections(self):
        if len(set(self.section_ids)) != len(self.section_ids):
            raise ValueError('確認的班別不得重複。')
        return self


# 確認結果中的一個班別。
class PlanConfirmationItem(StrictModel):
    section_id: UUIDStr
    status: Literal['PENDING', 'ENROLLED']


# 確認試排草案的回應。
class PlanConfirmation(StrictModel):
    plan_id: UUIDStr
    phase: Literal['INITIAL', 'ADD_DROP']
    items: list[PlanConfirmationItem]
    submitted_at: datetime
    notification_id: UUIDStr | None = Field(default=None, description='ADD_DROP 提交建立的選課確認信事件。')


# POST …/selection-plans/{plan}/confirm：確認試排草案（整批成功或整批回滾）。
@router.post(prefix + '/me/terms/{term_id}/selection-plans/{plan_id}/confirm', response_model=PlanConfirmation)
def plan_confirm(term_id: UUIDStr, plan_id: UUIDStr, body: PlanConfirmInput, request_key: RequestKey,
                 user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        status, data = reg.confirm_selection_plan(db, user['student_id'], term_id, plan_id,
                                                  body.section_ids, user['id'], request_key)
    return JSONResponse(status_code=status, content=data)


# POST /me/terms/{id}/enrollments：網頁加選（需 Idempotency-Key）。
@router.post(prefix + '/me/terms/{term_id}/enrollments')
def enrollment_add(term_id: UUIDStr, body: EnrollmentInput, request: Request, request_key: RequestKey,
                   user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        status, data = reg.enrollment_change(db, user['student_id'], term_id, body.section_id, user['id'], request_key, 'POST', request.url.path)
    return JSONResponse(status_code=status, content=data)


# DELETE /me/terms/{id}/enrollments/{section}：網頁退選（需 Idempotency-Key）。
@router.delete(prefix + '/me/terms/{term_id}/enrollments/{section_id}')
def enrollment_drop(term_id: UUIDStr, section_id: UUIDStr, request: Request, request_key: RequestKey,
                    user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        status, data = reg.enrollment_change(db, user['student_id'], term_id, section_id, user['id'], request_key, 'DELETE', request.url.path)
    return Response(status_code=status) if status == 204 else JSONResponse(status_code=status, content=data)


# GET …/timetable：我的課表。
@router.get(prefix + '/me/terms/{term_id}/timetable')
def timetable(term_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    return reg.get_timetable(db, user['student_id'], term_id)


# POST …/timetable/email：把課表寄到自己的信箱。
@router.post(prefix + '/me/terms/{term_id}/timetable/email', status_code=201)
def email_timetable(term_id: UUIDStr, request_key: RequestKey, user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        status, data = reg.queue_timetable_email(db, user['student_id'], term_id, user['id'], request_key)
    return JSONResponse(status_code=status, content=data)


# GET …/sections/{section}/eligibility：檢查目前是否符合選課條件。
@router.get(prefix + '/me/terms/{term_id}/sections/{section_id}/eligibility')
def eligibility(term_id: UUIDStr, section_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    return reg.eligibility(db, user['student_id'], term_id, section_id)
