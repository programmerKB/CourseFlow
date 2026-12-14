"""學期、課程與班別查詢，供公開課庫、教務管理及選課服務共用。"""
# 【檔案用途】學期、課程與班別的查詢（只讀），公開查課、教務管理與選課交易都用這裡。
# 【呼叫者】api/catalog.py（公開查課）、api/admin.py 與 services/admin.py（教務管理）、
#   services/registration.py 與 services/instructor.py（交易內取學期、班別並加鎖）

from sqlalchemy import exists, func, or_, select

from ..core.catalog_data import normalize_name
from ..core.config import settings
from ..core.db import database_now
from ..core.errors import DomainError
from ..core.models import (Application, Course, CourseAlias, CourseTopic, Department, Enrollment, Instructor, School,
                           Section, SectionMeeting, SectionPrerequisite, Term, Topic, User)


# 查詢未封存的學期。
def active_terms_query():
    return select(Term).where(Term.archived_at.is_(None))


# 查詢已公開的學期（有設定公開學期時只回傳那一個）。
def public_terms_query():
    stmt = active_terms_query().where(Term.catalog_published_at.is_not(None))
    if settings.public_initial_term_id:
        stmt = stmt.where(Term.id == settings.public_initial_term_id)
    return stmt


# 取得學期；找不到回 404。lock 可加資料列鎖，避免同時修改。
def get_term(db, term_id, lock=None, public=True):
    stmt = (public_terms_query() if public else active_terms_query()).where(Term.id == term_id)
    if lock:
        stmt = stmt.with_for_update(read=(lock == 'share'))
    term = db.scalar(stmt.execution_options(populate_existing=True))
    if term is None:
        raise DomainError(404, 'TERM_NOT_FOUND', '找不到公開學期。')
    return term


# 學期資料列轉成 API 回傳格式。
def term_dict(term):
    return {
        'id': term.id, 'code': term.code, 'start_date': term.start_date, 'end_date': term.end_date,
        'catalog_published_at': term.catalog_published_at, 'allocation_seed': term.allocation_seed,
        'initial_application_ratio': term.initial_application_ratio,
    }


# 列出學期（公開頁只列已公開的學期；教務管理列出全部未封存學期）。
def list_terms(db, *, public=True):
    stmt = public_terms_query() if public else active_terms_query()
    terms = db.scalars(stmt.order_by(Term.start_date.desc(), Term.code))
    return [term_dict(term) for term in terms]


# 每班初選登記人數上限：floor(名額 × 學期倍數)；學期未設定倍數時回 None（不限制）。
def application_limit(capacity, ratio):
    return None if ratio is None else int(capacity * ratio)


# 一次查出多個班別的完整資料（課程、教師、時段、先修、剩餘名額）。
def section_rows(db, ids):
    if not ids:
        return []
    enrollment_counts = (
        select(Enrollment.section_id, func.count().label('enrolled_count'))
        .where(Enrollment.status == 'ENROLLED', Enrollment.section_id.in_(ids))
        .group_by(Enrollment.section_id)
        .subquery()
    )
    # 初選待分發的登記人數（初選登記人數上限用）。
    application_counts = (
        select(Application.section_id, func.count().label('application_count'))
        .where(Application.status == 'PENDING', Application.section_id.in_(ids))
        .group_by(Application.section_id)
        .subquery()
    )
    rows = db.execute(
        select(Section, Course, Instructor, Department, School, func.coalesce(enrollment_counts.c.enrolled_count, 0),
               func.coalesce(application_counts.c.application_count, 0), Term.initial_application_ratio)
        .join(Term, Section.term_id == Term.id)
        .join(Course, Section.course_id == Course.id)
        .join(Instructor, Section.instructor_id == Instructor.id)
        .join(Department, Course.department_id == Department.id)
        .join(School, Department.school_id == School.id)
        .outerjoin(enrollment_counts, Section.id == enrollment_counts.c.section_id)
        .outerjoin(application_counts, Section.id == application_counts.c.section_id)
        .where(Section.id.in_(ids))
    ).all()
    meetings = {}
    meeting_rows = db.scalars(
        select(SectionMeeting)
        .where(SectionMeeting.section_id.in_(ids))
        .order_by(SectionMeeting.weekday, SectionMeeting.start_time)
    )
    for meeting in meeting_rows:
        meetings.setdefault(meeting.section_id, []).append({
            'id': meeting.id, 'weekday': meeting.weekday, 'start_time': meeting.start_time,
            'end_time': meeting.end_time, 'room': meeting.room,
        })
    prerequisites = {}
    prerequisite_rows = db.execute(
        select(SectionPrerequisite.section_id, Course)
        .join(Course, SectionPrerequisite.required_course_id == Course.id)
        .where(SectionPrerequisite.section_id.in_(ids))
    )
    for section_id, course in prerequisite_rows:
        prerequisites.setdefault(section_id, []).append({'id': course.id, 'code': course.code, 'title': course.title})
    topics = {}
    course_ids = {course.id for _, course, *_ in rows}
    topic_rows = db.execute(
        select(CourseTopic.course_id, Topic)
        .join(Topic, CourseTopic.topic_id == Topic.id)
        .where(CourseTopic.course_id.in_(course_ids))
        .order_by(Topic.code)
    )
    for course_id, topic in topic_rows:
        topics.setdefault(course_id, []).append({'code': topic.code, 'label': topic.label})
    at = database_now(db)
    result = {}
    for section, course, instructor, department, school, enrolled_count, application_count, ratio in rows:
        result[section.id] = {
            'id': section.id, 'term_id': section.term_id, 'course_id': course.id, 'code': course.code,
            'title': course.title, 'description': course.description, 'section_no': section.section_no,
            'department_id': department.id, 'department_name': department.name,
            'school_code': school.code, 'school_name': school.name, 'catalog_origin': course.catalog_origin,
            'source_url': course.source_url, 'topics': topics.get(course.id, []),
            'instructor_id': instructor.id, 'instructor_name': instructor.name,
            'credits': section.credits, 'capacity': section.capacity, 'enrolled_count': enrolled_count,
            'remaining': section.capacity - enrolled_count, 'is_selectable': section.is_selectable,
            'application_count': application_count, 'application_limit': application_limit(section.capacity, ratio),
            'meetings': meetings.get(section.id, []), 'prerequisites': prerequisites.get(section.id, []), 'as_of': at,
        }
    return [result[section_id] for section_id in ids if section_id in result]


# 取得一個班別；找不到回 404。lock=True 時鎖住該班（防止名額超賣）。
def get_section(db, term_id, section_id, lock=False):
    stmt = select(Section).where(Section.id == section_id, Section.term_id == term_id)
    if lock:
        stmt = stmt.with_for_update()
    section = db.scalar(stmt.execution_options(populate_existing=True))
    if not section:
        raise DomainError(404, 'SECTION_NOT_FOUND', '找不到此學期的班別。')
    return section


# 單一班別的完整資料。
def section_dict(db, section):
    return section_rows(db, [section.id])[0]


# 課程查詢：依關鍵字、系所、教師、星期、學校、主題篩選並分頁。
def list_sections(db, term_id, q=None, department_id=None, instructor=None, weekday=None, page=1, page_size=20,
                  *, school_code=None, topic_code=None, public=True):
    get_term(db, term_id, public=public)
    school_code = school_code.strip().upper() if school_code else None
    topic_code = topic_code.strip().lower() if topic_code else None
    stmt = (
        select(Section.id)
        .join(Course, Course.id == Section.course_id)
        .join(Instructor, Instructor.id == Section.instructor_id)
        .where(Section.term_id == term_id)
    )
    if q and (q := q.strip()):
        alias = select(CourseAlias.course_id).where(
            CourseAlias.course_id == Course.id, CourseAlias.normalized_alias == normalize_name(q),
        )
        stmt = stmt.where(or_(Course.code.icontains(q, autoescape=True), Course.title.icontains(q, autoescape=True),
                              exists(alias)))
    if department_id:
        stmt = stmt.where(Course.department_id == department_id)
    if instructor and (instructor := instructor.strip()):
        stmt = stmt.where(Instructor.name.icontains(instructor, autoescape=True))
    if school_code:
        stmt = stmt.join(Department, Course.department_id == Department.id).join(
            School, School.id == Department.school_id).where(School.code == school_code)
    if topic_code:
        topic = (select(CourseTopic.course_id).join(Topic, Topic.id == CourseTopic.topic_id)
                 .where(CourseTopic.course_id == Course.id, Topic.code == topic_code))
        stmt = stmt.where(exists(topic))
    if weekday:
        meeting = select(SectionMeeting.id).where(SectionMeeting.section_id == Section.id,
                                                  SectionMeeting.weekday == weekday)
        stmt = stmt.where(exists(meeting))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    page_query = stmt.order_by(Course.code, Section.section_no, Section.id).offset((page - 1) * page_size).limit(page_size)
    ids = list(db.scalars(page_query))
    return {'items': section_rows(db, ids), 'total': total, 'page': page, 'page_size': page_size, 'as_of': database_now(db)}


# 班別詳情（GET /terms/{id}/sections/{id}）：先確認學期可查，再回傳完整班別資料。
def section_detail(db, term_id, section_id, *, public=True):
    get_term(db, term_id, public=public)
    return section_dict(db, get_section(db, term_id, section_id))


# 列出所有系所與所屬學校（查課篩選用）。
def list_departments(db):
    rows = db.execute(
        select(Department, School)
        .join(School, School.id == Department.school_id)
        .order_by(School.code, Department.code)
    )
    return [
        {'id': department.id, 'code': department.code, 'name': department.name,
         'school_code': school.code, 'school_name': school.name}
        for department, school in rows
    ]


# 列出學校與其系所（查課的「學校 → 系所」兩層選單）。
def list_schools(db):
    rows = db.execute(
        select(School, Department)
        .outerjoin(Department, Department.school_id == School.id)
        .order_by(School.code, Department.code)
    )
    schools = {}
    for school, department in rows:
        entry = schools.setdefault(
            school.code, {'id': school.id, 'code': school.code, 'name': school.name, 'departments': []},
        )
        if department is not None:
            entry['departments'].append({'id': department.id, 'code': department.code, 'name': department.name})
    return list(schools.values())


# 列出課程主題（查課篩選用）。
def list_topics(db):
    return [{'code': topic.code, 'label': topic.label} for topic in db.scalars(select(Topic).order_by(Topic.code))]


# 教務管理「新增／編輯開課」表單的選項：課程、系所、教師。
def section_editor_options(db):
    courses = db.scalars(select(Course).order_by(Course.code))
    # 帳號已停用的教師（例如 migration 0010 停用的三校示範教師）不再列出，除非仍有班別由他授課。
    instructors = db.scalars(
        select(Instructor).outerjoin(User, User.id == Instructor.user_id)
        .where(or_(Instructor.user_id.is_(None), User.is_active.is_(True),
                   exists().where(Section.instructor_id == Instructor.id)))
        .order_by(Instructor.name, Instructor.department_id, Instructor.id))
    return {
        'courses': [{'id': course.id, 'code': course.code, 'title': course.title, 'department_id': course.department_id}
                    for course in courses],
        'departments': list_departments(db),
        'instructors': [{'id': instructor.id, 'name': instructor.name, 'department_id': instructor.department_id}
                        for instructor in instructors],
    }
