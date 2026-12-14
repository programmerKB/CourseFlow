"""Administrator routes (/admin): terms, registration periods, sections, publishing, allocation,
students' selections, email notifications and the agents' LLM inference statistics."""
# 【檔案用途】教務管理 API（/admin，限 ADMIN 角色）：學期、時段、班別、公開、分發、學生選課查詢、通知（含登入通知）、LLM 效能統計。

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select

from ..core.auth import admin_user
from ..core.config import settings
from ..core.db import get_db
from ..core.models import NotificationOutbox, User
from ..core.schemas import UUIDStr
from ..llm import llm_metrics, perf_charts
from ..services import admin, catalog as catalog_service
from ..services import registration as reg
from .common import prefix

router = APIRouter()


# GET /admin/catalog：課程與教師清單（新增班別時的選項）。
@router.get(prefix + '/admin/catalog')
def catalog(user=Depends(admin_user), db=Depends(get_db)):
    return catalog_service.section_editor_options(db)


# GET /admin/terms：所有學期（含草稿）。
@router.get(prefix + '/admin/terms')
def admin_terms(user=Depends(admin_user), db=Depends(get_db)):
    return catalog_service.list_terms(db, public=False)


# POST /admin/terms：建立學期。
@router.post(prefix + '/admin/terms', status_code=201)
def term_create(body: admin.TermInput, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.create_term(db, body, user['id'])


# GET …/registration：學期的選課狀態。
@router.get(prefix + '/admin/terms/{term_id}/registration')
def admin_registration(term_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    return reg.registration_status(db, catalog_service.get_term(db, term_id, public=False))


# PUT …/registration-periods：設定初選與加退選時段。
@router.put(prefix + '/admin/terms/{term_id}/registration-periods')
def period_update(term_id: UUIDStr, body: admin.PeriodsInput, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.set_periods(db, term_id, body, user['id'])


# PUT …/initial-application-limit：設定每班初選登記人數上限（名額 × 倍數，null 不限制）。
@router.put(prefix + '/admin/terms/{term_id}/initial-application-limit')
def initial_limit_update(term_id: UUIDStr, body: admin.InitialLimitInput, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.set_initial_limit(db, term_id, body, user['id'])


# GET …/sections：管理用班別列表。
@router.get(prefix + '/admin/terms/{term_id}/sections')
def admin_sections(term_id: UUIDStr, q: str | None = Query(None, max_length=100), department_id: UUIDStr | None = None,
                   instructor: str | None = Query(None, max_length=100), weekday: int | None = Query(None, ge=1, le=7),
                   school_code: str | None = Query(None, max_length=16), topic_code: str | None = Query(None, max_length=64),
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=50),
                   user=Depends(admin_user), db=Depends(get_db)):
    return catalog_service.list_sections(db, term_id, q, department_id, instructor, weekday, page, page_size,
                                         school_code=school_code, topic_code=topic_code, public=False)


# POST …/sections：新增班別。
@router.post(prefix + '/admin/terms/{term_id}/sections', status_code=201)
def section_create(term_id: UUIDStr, body: admin.SectionInput, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.save_section(db, term_id, body, user['id'])


# GET …/sections/{id}：班別詳情（管理用）。
@router.get(prefix + '/admin/terms/{term_id}/sections/{section_id}')
def admin_section_detail(term_id: UUIDStr, section_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    return catalog_service.section_detail(db, term_id, section_id, public=False)


# PATCH …/sections/{id}：修改班別。
@router.patch(prefix + '/admin/terms/{term_id}/sections/{section_id}')
def section_patch(term_id: UUIDStr, section_id: UUIDStr, body: admin.SectionPatch, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.save_section(db, term_id, body, user['id'], section_id)


# POST …/publish：公開學期課表。
@router.post(prefix + '/admin/terms/{term_id}/publish')
def term_publish(term_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.publish(db, term_id, user['id'])


# POST …/allocation：執行初選分發（每學期只會執行一次）。
@router.post(prefix + '/admin/terms/{term_id}/allocation')
def allocation(term_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return reg.allocate(db, term_id, user['id'])


# 一筆寄信紀錄（管理頁的通知列表）。
def notification_dict(n):
    return {'id': n.id, 'type': n.type, 'status': n.status, 'attempt_count': n.attempt_count,
            'next_attempt_at': n.next_attempt_at, 'sent_at': n.sent_at, 'last_error': n.last_error,
            'provider_message_id': n.provider_message_id}


# 依條件分頁列出寄信紀錄，最新的在前。
def notification_page(db, condition, page, page_size):
    rows = db.scalars(select(NotificationOutbox).where(condition)
                      .order_by(NotificationOutbox.next_attempt_at.desc(), NotificationOutbox.id)
                      .offset((page - 1) * page_size).limit(page_size))
    return {'items': [notification_dict(n) for n in rows]}


# GET …/notifications：通知信寄送狀態。
@router.get(prefix + '/admin/terms/{term_id}/notifications')
def notifications(term_id: UUIDStr, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100), user=Depends(admin_user), db=Depends(get_db)):
    catalog_service.get_term(db, term_id, public=False)
    return notification_page(db, NotificationOutbox.term_id == term_id, page, page_size)


# GET /admin/notifications：不屬於學期的帳號通知（登入通知 LOGIN_ALERT）的寄送狀態，
# 附收件帳號與登入的裝置、IP，供管理員稽核。
@router.get(prefix + '/admin/notifications')
def account_notifications(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100),
                          user=Depends(admin_user), db=Depends(get_db)):
    rows = db.execute(select(NotificationOutbox, User.login).join(User, User.id == NotificationOutbox.recipient_user_id)
                      .where(NotificationOutbox.term_id.is_(None))
                      .order_by(NotificationOutbox.next_attempt_at.desc(), NotificationOutbox.id)
                      .offset((page - 1) * page_size).limit(page_size))
    items = []
    for n, login in rows:
        p = n.payload or {}
        ip = p.get('ip') or ''
        network = f'（{p["network"]}）' if p.get('network') else ''
        detail = ' · '.join(part for part in (p.get('device'), ip + network if ip else '') if part)
        items.append({**notification_dict(n), 'recipient_login': login, 'detail': detail})
    return {'items': items}


# GET …/students：學生選課總覽（可依學號、姓名或帳號搜尋）。
@router.get(prefix + '/admin/terms/{term_id}/students')
def admin_students(term_id: UUIDStr, q: str | None = Query(None, max_length=100), page: int = Query(1, ge=1),
                   page_size: int = Query(50, ge=1, le=100), user=Depends(admin_user), db=Depends(get_db)):
    return admin.list_students(db, term_id, q, page, page_size)


# GET …/students/{student}/timetable：一位學生的課表（正式選課與待分發），不需登入學生帳號。
@router.get(prefix + '/admin/terms/{term_id}/students/{student_id}/timetable')
def admin_student_timetable(term_id: UUIDStr, student_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    return admin.student_timetable(db, term_id, student_id)


MetricDays = Annotated[int, Query(ge=1, le=365, description='統計最近幾天的 Agent 推論紀錄。')]


# GET /admin/llm-metrics：Agent 推論效能摘要（耗時、tokens/s、RAM / VRAM）。
@router.get(prefix + '/admin/llm-metrics')
def llm_metrics_summary(days: MetricDays = 7, user=Depends(admin_user), db=Depends(get_db)):
    """Agent LLM inference statistics: latency, tokens/s and model RAM/VRAM per agent."""
    rows = llm_metrics.recent_rows(db, days=days)
    return {'enabled': settings.llm_metrics_enabled, 'days': days, 'model': settings.llama_model,
            'cold_load_ms': llm_metrics.COLD_LOAD_MS, 'summary': llm_metrics.summarize(rows),
            'memory': llm_metrics.memory_overview(rows), 'recent': rows[-20:][::-1]}


# GET /admin/llm-metrics/export.csv：下載逐次推論紀錄。
@router.get(prefix + '/admin/llm-metrics/export.csv')
def llm_metrics_csv(days: MetricDays = 7, user=Depends(admin_user), db=Depends(get_db)):
    body = llm_metrics.to_csv(llm_metrics.recent_rows(db, days=days), llm_metrics.RAW_FIELDS)
    # A byte-order mark lets Excel open the UTF-8 file with the right encoding.
    return Response('﻿' + body, media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="llm-agent-calls-{days}d.csv"',
                             'Cache-Control': 'no-store'})


# GET /admin/llm-metrics/charts/{latency|speed|memory}.svg：效能長條圖。
@router.get(prefix + '/admin/llm-metrics/charts/{name}.svg')
def llm_metrics_chart(name: Literal['latency', 'speed', 'memory'], days: MetricDays = 7,
                      user=Depends(admin_user), db=Depends(get_db)):
    rows = llm_metrics.recent_rows(db, days=days)
    if name == 'memory':
        memory = llm_metrics.memory_overview(rows)
        svg = perf_charts.memory_chart(memory, note=llm_metrics.memory_note(memory))
    else:
        summary = llm_metrics.summarize(rows)
        svg = perf_charts.latency_chart(summary) if name == 'latency' else perf_charts.speed_chart(summary)
    return Response(svg, media_type='image/svg+xml',
                    headers={'Cache-Control': 'no-store', 'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'"})
