"""Administrator services: term drafts, registration periods, sections and catalog publishing."""
# 【檔案用途】教務管理：建立學期、設定選課時段、新增 / 修改班別、公開課表。
# 【呼叫者】api/admin.py（限 ADMIN 角色）

from datetime import date, datetime, time
from decimal import Decimal
from pydantic import Field, model_validator
from sqlalchemy import select, delete, func, or_
from ..core.models import (Term, RegistrationPeriod, Section, SectionMeeting, SectionPrerequisite, Course,
                           Instructor, Enrollment, Application, Department, School, Student, StudentTerm, User)
from ..core.errors import DomainError
from ..core.schemas import UUIDStr, StrictModel
from .admission import effective_credit_limit
from .catalog import get_section, get_term, section_dict, term_dict
from .registration import audit, now, timetable_snapshot


# 建立學期的輸入：代碼、起訖日。
class TermInput(StrictModel):
    code: str = Field(min_length=1, max_length=64)
    start_date: date
    end_date: date
    allocation_seed: str = Field(min_length=1, max_length=200)

    # 開始日不能晚於結束日。
    @model_validator(mode='after')
    def dates(self):
        if self.start_date > self.end_date:
            raise ValueError('學期開始日須早於或等於結束日')
        return self


# 一個選課時段（INITIAL 或 ADD_DROP）的起訖時間。
class Period(StrictModel):
    kind: str = Field(pattern='^(INITIAL|ADD_DROP)$')
    starts_at: datetime
    ends_at: datetime

    # 時間必須含時區，且開始早於結束。
    @model_validator(mode='after')
    def times(self):
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError('時間必須包含時區')
        if self.starts_at >= self.ends_at:
            raise ValueError('開放時間必須早於截止時間')
        return self


# 一次設定兩個時段（初選 + 加退選）。
class PeriodsInput(StrictModel):
    periods: list[Period] = Field(min_length=2, max_length=2)
    allocation_seed: str | None = Field(default=None, min_length=1, max_length=200)

    # 兩個時段都要有，且初選必須在加退選之前結束。
    @model_validator(mode='after')
    def ordered(self):
        p = {x.kind: x for x in self.periods}
        if len(p) != 2 or p['INITIAL'].ends_at > p['ADD_DROP'].starts_at:
            raise ValueError('初選必須先於加退選，兩個時段不能重疊')
        return self


# 一個上課時段（星期、開始、結束）。
class Meeting(StrictModel):
    weekday: int = Field(ge=1, le=7)
    start_time: time
    end_time: time
    room: str = Field(default='', max_length=255)

    # 上課開始時間必須早於結束時間。
    @model_validator(mode='after')
    def ordered(self):
        if self.start_time.tzinfo or self.end_time.tzinfo or self.start_time >= self.end_time:
            raise ValueError('請填寫有效的本地開始及結束時間')
        return self


# 新增班別的輸入。
class SectionInput(StrictModel):
    course_id: UUIDStr
    section_no: str = Field(min_length=1, max_length=32)
    instructor_id: UUIDStr
    credits: Decimal = Field(gt=0, le=99.9, decimal_places=1)
    capacity: int = Field(ge=0, le=10000)
    is_selectable: bool = True
    meetings: list[Meeting] = Field(min_length=1, max_length=20)
    prerequisite_course_ids: list[UUIDStr] = Field(default_factory=list, max_length=30)


# 修改班別的輸入（只帶要改的欄位）。
class SectionPatch(StrictModel):
    course_id: UUIDStr | None = None
    section_no: str | None = Field(default=None, min_length=1, max_length=32)
    instructor_id: UUIDStr | None = None
    credits: Decimal | None = Field(default=None, gt=0, le=99.9, decimal_places=1)
    capacity: int | None = Field(default=None, ge=0, le=10000)
    is_selectable: bool | None = None
    meetings: list[Meeting] | None = Field(default=None, min_length=1, max_length=20)
    prerequisite_course_ids: list[UUIDStr] | None = Field(default=None, max_length=30)


# 檢查班別資料：課程與教師存在、先修不能是自己、同班上課時段不重疊、班別序號不重複。
def validate_section(db, data):
    if not db.get(Course, data['course_id']) or not db.get(Instructor, data['instructor_id']):
        raise DomainError(422, 'INVALID_CATALOG_REFERENCE', '課程或教師不存在。')
    if data['course_id'] in data['prerequisite_course_ids']:
        raise DomainError(422, 'INVALID_PREREQUISITE', '課程不能以自己作為先修科目。')
    for cid in data['prerequisite_course_ids']:
        if not db.get(Course, cid):
            raise DomainError(422, 'INVALID_PREREQUISITE', '先修科目不存在。')
    meetings = data['meetings']
    for index, a in enumerate(meetings):
        for b in meetings[index + 1:]:
            if a['weekday'] == b['weekday'] and a['start_time'] < b['end_time'] and b['start_time'] < a['end_time']:
                raise DomainError(422, 'MEETING_OVERLAP', '同班上課時間不能重疊。')
    duplicate = db.scalar(select(Section.id).where(Section.term_id == data['term_id'], Section.course_id == data['course_id'], Section.section_no == data['section_no'], Section.id != data.get('id')))
    if duplicate:
        raise DomainError(409, 'SECTION_EXISTS', '此課程班別序號已存在。')


# 建立新學期（草稿）。
def create_term(db, data, actor):
    if db.scalar(select(Term.id).where(Term.code == data.code)):
        raise DomainError(409, 'TERM_EXISTS', '學期代碼已存在。')
    t = Term(**data.model_dump())
    db.add(t)
    db.flush()
    audit(db, actor, t.id, 'TERM_CREATED', 'term', t.id, data.model_dump(mode='json'))
    return term_dict(t)


# 設定初選與加退選時段（學期公開後不能再改）。
def set_periods(db, term_id, data, actor):
    t = get_term(db, term_id, 'update', public=False)
    if t.catalog_published_at:
        raise DomainError(409, 'CATALOG_FROZEN', '學期公開後不可更改時段或分發種子。')
    for value in data.periods:
        p = db.get(RegistrationPeriod, (term_id, value.kind))
        if p:
            p.starts_at, p.ends_at = value.starts_at, value.ends_at
        else:
            db.add(RegistrationPeriod(term_id=term_id, **value.model_dump()))
    if data.allocation_seed is not None:
        t.allocation_seed = data.allocation_seed
    audit(db, actor, term_id, 'PERIODS_UPDATED', 'term', term_id, data.model_dump(mode='json'))
    return {'periods': [x.model_dump() for x in data.periods]}


# 初選登記人數上限倍數：1.0～10.0、最多一位小數；null 表示不限制。
class InitialLimitInput(StrictModel):
    initial_application_ratio: Decimal | None = Field(ge=1, le=10, decimal_places=1)


# 設定每班初選登記人數上限（名額 × 倍數）。只影響之後的登記，既有登記保留；學期公開後仍可調整。
def set_initial_limit(db, term_id, data, actor):
    t = get_term(db, term_id, 'update', public=False)
    t.initial_application_ratio = data.initial_application_ratio
    audit(db, actor, term_id, 'INITIAL_LIMIT_UPDATED', 'term', term_id, data.model_dump(mode='json'))
    db.flush()
    return term_dict(t)


# 新增或修改班別（含上課時段、先修、名額）。
def save_section(db, term_id, data, actor, section_id=None):
    term = get_term(db, term_id, 'update', public=False)
    section = get_section(db, term_id, section_id, True) if section_id else None
    changes = data.model_dump(exclude_unset=True)
    if any(v is None for v in changes.values()):
        raise DomainError(422, 'NULL_FIELD', '班別欄位不能是 null。')
    if term.catalog_published_at:
        if not section or any(k != 'capacity' for k in changes):
            raise DomainError(409, 'CATALOG_FROZEN', '學期公開後只可調整容量。')
        n = db.scalar(select(func.count()).select_from(Enrollment).where(Enrollment.section_id == section_id, Enrollment.status == 'ENROLLED'))
        if changes.get('capacity', section.capacity) < n:
            raise DomainError(409, 'CAPACITY_BELOW_ENROLLED', '新容量不可少於目前有效選課人數。', {'enrolled_count': n})
        old = section.capacity
        section.capacity = changes.get('capacity', old)
        audit(db, actor, term_id, 'CAPACITY_UPDATED', 'section', section_id, {'before': old, 'after': section.capacity})
    else:
        if section:
            existing = section_dict(db, section)
            full = {k: getattr(section, k) for k in ('course_id', 'section_no', 'instructor_id', 'credits', 'capacity', 'is_selectable')}
            full['meetings'] = [{k: m[k] for k in ('weekday', 'start_time', 'end_time', 'room')} for m in existing['meetings']]
            full['prerequisite_course_ids'] = [p['id'] for p in existing['prerequisites']]
            full.update(changes)
        else:
            full = data.model_dump()
        validate_section(db, {**full, 'term_id': term_id, 'id': section_id})
        # 新指派的教師必須能登入（否則沒有人能查名單、登成績）；原本的教師保留不檢查。
        if (section is None or full['instructor_id'] != section.instructor_id) and db.scalar(
                select(User.id).join(Instructor, Instructor.user_id == User.id)
                .where(Instructor.id == full['instructor_id'], User.is_active.is_(False))):
            raise DomainError(422, 'INSTRUCTOR_INACTIVE', '此教師的帳號已停用，請選擇其他授課教師。')
        attrs = {k: v for k, v in full.items() if k not in ('meetings', 'prerequisite_course_ids')}
        if not section:
            section = Section(term_id=term_id, **attrs)
            db.add(section)
            db.flush()
        else:
            for k, v in attrs.items():
                setattr(section, k, v)
            db.execute(delete(SectionMeeting).where(SectionMeeting.section_id == section_id))
            db.execute(delete(SectionPrerequisite).where(SectionPrerequisite.section_id == section_id))
        db.add_all([SectionMeeting(section_id=section.id, **m) for m in full['meetings']])
        db.add_all([SectionPrerequisite(section_id=section.id, required_course_id=cid) for cid in set(full['prerequisite_course_ids'])])
        audit(db, actor, term_id, 'SECTION_UPDATED' if section_id else 'SECTION_CREATED', 'section', section.id, {'fields': list(changes)})
    db.flush()
    return section_dict(db, section)


# 公開學期課表：之後學生才看得到、才能選課。
def publish(db, term_id, actor):
    term = get_term(db, term_id, 'update', public=False)
    if term.catalog_published_at:
        return term_dict(term)
    periods = list(db.scalars(select(RegistrationPeriod).where(RegistrationPeriod.term_id == term_id)))
    try:
        PeriodsInput(periods=[Period(kind=p.kind, starts_at=p.starts_at, ends_at=p.ends_at) for p in periods])
    except ValueError:
        raise DomainError(409, 'INVALID_PERIODS', '請先設定不重疊的初選與加退選時間。')
    for s in db.scalars(select(Section).where(Section.term_id == term_id)):
        d = section_dict(db, s)
        if not d['meetings']:
            raise DomainError(409, 'MEETINGS_REQUIRED', '每班至少需要一個上課時段。')
        validate_section(db, {**d, 'prerequisite_course_ids': [p['id'] for p in d['prerequisites']]})
    term.catalog_published_at = now(db)
    audit(db, actor, term_id, 'CATALOG_PUBLISHED', 'term', term_id)
    return term_dict(term)


# 教務查詢學生選課（唯讀）：本學期有修課資格的學生，附正式選課學分、門數與待分發門數。
def list_students(db, term_id, q=None, page=1, page_size=50):
    get_term(db, term_id, public=False)
    enrolled = (Enrollment.student_id == Student.id, Enrollment.term_id == term_id, Enrollment.status == 'ENROLLED')
    enrolled_count = select(func.count()).select_from(Enrollment).where(*enrolled).scalar_subquery()
    enrolled_credits = (select(func.coalesce(func.sum(Section.credits), 0)).select_from(Enrollment)
                        .join(Section, Section.id == Enrollment.section_id).where(*enrolled).scalar_subquery())
    pending_count = (select(func.count()).select_from(Application)
                     .where(Application.student_id == Student.id, Application.term_id == term_id,
                            Application.status == 'PENDING').scalar_subquery())
    stmt = (select(Student.id, Student.student_no, Student.name, User.login, Department.name, School.name,
                   StudentTerm.credit_limit, enrolled_count, enrolled_credits, pending_count)
            .join(StudentTerm, StudentTerm.student_id == Student.id)
            .join(User, User.id == Student.user_id)
            .join(Department, Department.id == Student.department_id)
            .join(School, School.id == Department.school_id)
            .where(StudentTerm.term_id == term_id))
    if q and (q := q.strip()):
        stmt = stmt.where(or_(Student.student_no.icontains(q, autoescape=True), Student.name.icontains(q, autoescape=True),
                              User.login.icontains(q, autoescape=True)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(Student.student_no, Student.id).offset((page - 1) * page_size).limit(page_size))
    items = [{'id': sid, 'student_no': no, 'name': name, 'login': login, 'department_name': department,
              'school_name': school, 'credit_limit': effective_credit_limit(limit), 'enrolled_count': count,
              'total_credits': credits, 'pending_count': pending}
             for sid, no, name, login, department, school, limit, count, credits, pending in rows]
    return {'items': items, 'total': total, 'page': page, 'page_size': page_size, 'as_of': now(db)}


# 教務查看一位學生本學期的課表（與學生「我的課表」相同內容，唯讀）。
def student_timetable(db, term_id, student_id):
    get_term(db, term_id, public=False)
    row = db.execute(select(Student, StudentTerm, User.login).join(StudentTerm, StudentTerm.student_id == Student.id)
                     .join(User, User.id == Student.user_id)
                     .where(Student.id == student_id, StudentTerm.term_id == term_id)).first()
    if not row:
        raise DomainError(404, 'STUDENT_NOT_FOUND', '找不到此學期的這位學生。')
    student, st, login = row
    return {'student': {'id': student.id, 'student_no': student.student_no, 'name': student.name, 'login': login},
            **timetable_snapshot(db, st)}
