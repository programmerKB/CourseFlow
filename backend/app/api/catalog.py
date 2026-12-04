"""Public catalog routes (no sign-in): terms, schools, departments, topics and sections."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from ..core.db import get_db
from ..core.models import Department, School, Term, Topic
from ..core.schemas import UUIDStr
from ..services import admin
from ..services import registration as reg
from .common import prefix

router = APIRouter()


@router.get(prefix + '/terms')
def terms(db=Depends(get_db)):
    return [admin.term_dict(t) for t in db.scalars(reg.public_terms_query().order_by(Term.start_date.desc(), Term.code))]


@router.get(prefix + '/departments')
def departments(db=Depends(get_db)):
    return [{'id': d.id, 'code': d.code, 'name': d.name, 'school_code': s.code, 'school_name': s.name}
            for d, s in db.execute(select(Department, School).join(School, School.id == Department.school_id)
                                   .order_by(School.code, Department.code))]


@router.get(prefix + '/schools')
def schools(db=Depends(get_db)):
    rows = db.execute(select(School, Department).outerjoin(Department, Department.school_id == School.id)
                      .order_by(School.code, Department.code))
    result = {}
    for school, department in rows:
        entry = result.setdefault(school.code, {'id': school.id, 'code': school.code, 'name': school.name,
                                               'departments': []})
        if department:
            entry['departments'].append({'id': department.id, 'code': department.code, 'name': department.name})
    return list(result.values())


@router.get(prefix + '/topics')
def topics(db=Depends(get_db)):
    return [{'code': topic.code, 'label': topic.label} for topic in db.scalars(select(Topic).order_by(Topic.code))]


@router.get(prefix + '/terms/{term_id}/registration')
def registration(term_id: UUIDStr, db=Depends(get_db)):
    return reg.registration_status(db, reg.get_term(db, term_id))


@router.get(prefix + '/terms/{term_id}/sections')
def sections(term_id: UUIDStr, q: str | None = Query(None, max_length=100), department_id: UUIDStr | None = None,
             instructor: str | None = Query(None, max_length=100), weekday: int | None = Query(None, ge=1, le=7),
             school_code: str | None = Query(None, max_length=16), topic_code: str | None = Query(None, max_length=64),
             page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=50), db=Depends(get_db)):
    reg.get_term(db, term_id)
    return reg.list_sections(db, term_id, q, department_id, instructor, weekday, page, page_size,
                             school_code=school_code.strip().upper() if school_code else None,
                             topic_code=topic_code.strip().lower() if topic_code else None)


@router.get(prefix + '/terms/{term_id}/sections/{section_id}')
def section_detail(term_id: UUIDStr, section_id: UUIDStr, db=Depends(get_db)):
    reg.get_term(db, term_id)
    return reg.section_dict(db, reg.get_section(db, term_id, section_id))
