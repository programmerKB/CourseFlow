"""Signed-in student routes (/me): initial applications, add/drop, plan confirmation and timetable."""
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


@router.put(prefix + '/me/terms/{term_id}/applications/{section_id}')
def application_add(term_id: UUIDStr, section_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        return reg.apply(db, user['student_id'], term_id, section_id, user['id'])


@router.delete(prefix + '/me/terms/{term_id}/applications/{section_id}', status_code=204)
def application_cancel(term_id: UUIDStr, section_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        reg.cancel_application(db, user['student_id'], term_id, section_id, user['id'])


@router.get(prefix + '/me/terms/{term_id}/applications')
def application_list(term_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    return reg.applications(db, user['student_id'], term_id)


class EnrollmentInput(StrictModel):
    section_id: UUIDStr


class PlanConfirmInput(StrictModel):
    section_ids: list[UUIDStr] = Field(min_length=1, max_length=5)

    @model_validator(mode='after')
    def distinct_sections(self):
        if len(set(self.section_ids)) != len(self.section_ids):
            raise ValueError('確認的班別不得重複。')
        return self


class PlanConfirmationItem(StrictModel):
    section_id: UUIDStr
    status: Literal['PENDING', 'ENROLLED']


class PlanConfirmation(StrictModel):
    plan_id: UUIDStr
    phase: Literal['INITIAL', 'ADD_DROP']
    items: list[PlanConfirmationItem]
    submitted_at: datetime
    notification_id: UUIDStr | None = Field(default=None, description='ADD_DROP 提交建立的選課確認信事件。')


@router.post(prefix + '/me/terms/{term_id}/selection-plans/{plan_id}/confirm', response_model=PlanConfirmation)
def plan_confirm(term_id: UUIDStr, plan_id: UUIDStr, body: PlanConfirmInput, request_key: RequestKey,
                 user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        status, data = reg.confirm_selection_plan(db, user['student_id'], term_id, plan_id,
                                                  body.section_ids, user['id'], request_key)
    return JSONResponse(status_code=status, content=data)


@router.post(prefix + '/me/terms/{term_id}/enrollments')
def enrollment_add(term_id: UUIDStr, body: EnrollmentInput, request: Request, request_key: RequestKey,
                   user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        status, data = reg.enrollment_change(db, user['student_id'], term_id, body.section_id, user['id'], request_key, 'POST', request.url.path)
    return JSONResponse(status_code=status, content=data)


@router.delete(prefix + '/me/terms/{term_id}/enrollments/{section_id}')
def enrollment_drop(term_id: UUIDStr, section_id: UUIDStr, request: Request, request_key: RequestKey,
                    user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        status, data = reg.enrollment_change(db, user['student_id'], term_id, section_id, user['id'], request_key, 'DELETE', request.url.path)
    return Response(status_code=status) if status == 204 else JSONResponse(status_code=status, content=data)


@router.get(prefix + '/me/terms/{term_id}/timetable')
def timetable(term_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    return reg.get_timetable(db, user['student_id'], term_id)


@router.post(prefix + '/me/terms/{term_id}/timetable/email', status_code=201)
def email_timetable(term_id: UUIDStr, request_key: RequestKey, user=Depends(student_user), db=Depends(get_db)):
    with db.begin():
        status, data = reg.queue_timetable_email(db, user['student_id'], term_id, user['id'], request_key)
    return JSONResponse(status_code=status, content=data)


@router.get(prefix + '/me/terms/{term_id}/sections/{section_id}/eligibility')
def eligibility(term_id: UUIDStr, section_id: UUIDStr, user=Depends(student_user), db=Depends(get_db)):
    return reg.eligibility(db, user['student_id'], term_id, section_id)
