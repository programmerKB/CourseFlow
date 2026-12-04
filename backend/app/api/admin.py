"""Administrator routes (/admin): terms, registration periods, sections, publishing, allocation,
email notifications and the agents' LLM inference statistics."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select

from ..core.auth import admin_user
from ..core.config import settings
from ..core.db import get_db
from ..core.models import Course, Instructor, NotificationOutbox, Term
from ..core.schemas import UUIDStr
from ..llm import llm_metrics, perf_charts
from ..services import admin
from ..services import registration as reg
from .catalog import departments
from .common import prefix

router = APIRouter()


@router.get(prefix + '/admin/catalog')
def catalog(user=Depends(admin_user), db=Depends(get_db)):
    return {'courses': [{'id': c.id, 'code': c.code, 'title': c.title, 'department_id': c.department_id} for c in db.scalars(select(Course).order_by(Course.code))],
            'departments': departments(db),
            'instructors': [{'id': i.id, 'name': i.name, 'department_id': i.department_id}
                            for i in db.scalars(select(Instructor).order_by(Instructor.name, Instructor.department_id, Instructor.id))]}


@router.get(prefix + '/admin/terms')
def admin_terms(user=Depends(admin_user), db=Depends(get_db)):
    return [admin.term_dict(t) for t in db.scalars(reg.active_terms_query().order_by(Term.start_date.desc(), Term.code))]


@router.post(prefix + '/admin/terms', status_code=201)
def term_create(body: admin.TermInput, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.create_term(db, body, user['id'])


@router.get(prefix + '/admin/terms/{term_id}/registration')
def admin_registration(term_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    return reg.registration_status(db, reg.get_term(db, term_id, public=False))


@router.put(prefix + '/admin/terms/{term_id}/registration-periods')
def period_update(term_id: UUIDStr, body: admin.PeriodsInput, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.set_periods(db, term_id, body, user['id'])


@router.get(prefix + '/admin/terms/{term_id}/sections')
def admin_sections(term_id: UUIDStr, q: str | None = Query(None, max_length=100), department_id: UUIDStr | None = None,
                   instructor: str | None = Query(None, max_length=100), weekday: int | None = Query(None, ge=1, le=7),
                   school_code: str | None = Query(None, max_length=16), topic_code: str | None = Query(None, max_length=64),
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=50),
                   user=Depends(admin_user), db=Depends(get_db)):
    reg.get_term(db, term_id, public=False)
    return reg.list_sections(db, term_id, q, department_id, instructor, weekday, page, page_size,
                             school_code=school_code.strip().upper() if school_code else None,
                             topic_code=topic_code.strip().lower() if topic_code else None)


@router.post(prefix + '/admin/terms/{term_id}/sections', status_code=201)
def section_create(term_id: UUIDStr, body: admin.SectionInput, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.save_section(db, term_id, body, user['id'])


@router.get(prefix + '/admin/terms/{term_id}/sections/{section_id}')
def admin_section_detail(term_id: UUIDStr, section_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    reg.get_term(db, term_id, public=False)
    return reg.section_dict(db, reg.get_section(db, term_id, section_id))


@router.patch(prefix + '/admin/terms/{term_id}/sections/{section_id}')
def section_patch(term_id: UUIDStr, section_id: UUIDStr, body: admin.SectionPatch, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.save_section(db, term_id, body, user['id'], section_id)


@router.post(prefix + '/admin/terms/{term_id}/publish')
def term_publish(term_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return admin.publish(db, term_id, user['id'])


@router.post(prefix + '/admin/terms/{term_id}/allocation')
def allocation(term_id: UUIDStr, user=Depends(admin_user), db=Depends(get_db)):
    with db.begin():
        return reg.allocate(db, term_id, user['id'])


@router.get(prefix + '/admin/terms/{term_id}/notifications')
def notifications(term_id: UUIDStr, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=100), user=Depends(admin_user), db=Depends(get_db)):
    reg.get_term(db, term_id, public=False)
    return {'items': [{'id': n.id, 'type': n.type, 'status': n.status, 'attempt_count': n.attempt_count,
                       'next_attempt_at': n.next_attempt_at, 'sent_at': n.sent_at, 'last_error': n.last_error,
                       'provider_message_id': n.provider_message_id}
                      for n in db.scalars(select(NotificationOutbox).where(NotificationOutbox.term_id == term_id).order_by(NotificationOutbox.next_attempt_at.desc(), NotificationOutbox.id).offset((page - 1) * page_size).limit(page_size))]}


MetricDays = Annotated[int, Query(ge=1, le=365, description='統計最近幾天的 Agent 推論紀錄。')]


@router.get(prefix + '/admin/llm-metrics')
def llm_metrics_summary(days: MetricDays = 7, user=Depends(admin_user), db=Depends(get_db)):
    """Agent LLM inference statistics: latency, tokens/s and model RAM/VRAM per agent."""
    rows = llm_metrics.recent_rows(db, days=days)
    return {'enabled': settings.llm_metrics_enabled, 'days': days, 'model': settings.llama_model,
            'cold_load_ms': llm_metrics.COLD_LOAD_MS, 'summary': llm_metrics.summarize(rows),
            'memory': llm_metrics.memory_overview(rows), 'recent': rows[-20:][::-1]}


@router.get(prefix + '/admin/llm-metrics/export.csv')
def llm_metrics_csv(days: MetricDays = 7, user=Depends(admin_user), db=Depends(get_db)):
    body = llm_metrics.to_csv(llm_metrics.recent_rows(db, days=days), llm_metrics.RAW_FIELDS)
    # A byte-order mark lets Excel open the UTF-8 file with the right encoding.
    return Response('﻿' + body, media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="llm-agent-calls-{days}d.csv"',
                             'Cache-Control': 'no-store'})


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
