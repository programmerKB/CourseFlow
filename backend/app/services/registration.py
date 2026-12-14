"""Registration rules and mutations. Call mutations inside one caller-owned transaction.

Lock order: term (share for students / update for administrators), student_term,
selection plan (batch only), sections by ID. These transactions perform database operations exclusively.
"""
# 【檔案用途】選課核心規則與交易（網頁、英文 Agent、中文助理、語音全部共用這一份）。
# 【對應老師需求】T-02 網頁加退選、T-04 不得衝堂、T-05 每學期最多 18 學分、T-03 加選成功排入確認信、T-13 共用資料庫
# 【最重要的函式】add_enrollment / drop_enrollment（加選 / 退選）、allocate（初選分發）；
#   資格的 7 項檢查 evaluate_admission 在 admission.py，這裡匯入後在交易內使用。
# 【注意】會修改資料的函式都要在呼叫者開的同一個交易內執行，失敗就整筆回滾。

import hashlib
import json
from datetime import timezone
from decimal import Decimal
from typing import NamedTuple
from urllib.parse import urlencode
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select

from ..core.db import database_now as now
from ..core.errors import DomainError
from ..core.models import (AllocationRun, Application, ApplicationGrade, AuditEvent, Course, CourseCompletion,
                           Enrollment, Grade, IdempotencyKey, NotificationOutbox, RegistrationPeriod, Section, SelectionPlan,
                           SelectionPlanItem, Student, StudentTerm, Term, User)
# 匯入純規則，讓既有的選課與推薦呼叫者共用相同判定。
from .admission import (AdmissionState, baseline_credits, effective_credit_limit,
                        evaluate_admission, within_availability)
from .catalog import get_section, get_term, section_dict, section_rows
from .mailbox import recipient

REASONS = {
    'SECTION_UNAVAILABLE': '此班別目前未開放選課。',
    'ALREADY_ENROLLED': '已選上同一課程，不能跨班重複修課。',
    'APPLICATION_EXISTS': '已登記同課程的班別，請先取消原登記。',
    'PREREQUISITE_MISSING': '尚未在先前學期通過全部先修科目。',
    'TIME_CONFLICT': '此班別與目前課表或已登記班別的上課時間重疊。',
    'CREDIT_LIMIT_EXCEEDED': '加選後總學分超過本學期學分上限（每學期最多 18 學分）。',
    'SECTION_FULL': '此班別已額滿。',
    'APPLICATION_LIMIT_REACHED': '此班別的初選登記人數已達上限，請改登記其他班別，或於加退選期間再加選。',
    'REGISTRATION_CLOSED': '目前不在可操作的選課階段。',
}
CONFIRMATION_TYPE = 'REGISTRATION_CONFIRMATION'


# 目前是哪個階段：UPCOMING 未開始、INITIAL 初選、AWAITING_ALLOCATION 待分發、RESULTS 已公布、ADD_DROP 加退選、CLOSED 已結束。
def phase(db, term, at=None):
    periods = list(db.scalars(select(RegistrationPeriod).where(RegistrationPeriod.term_id == term.id)))
    published = db.scalar(select(AllocationRun.id).where(AllocationRun.term_id == term.id)) is not None
    return phase_from_rows(term, at or now(db), periods, published)


# 依時段資料與是否已分發推算階段（每學期依序：初選 → 分發 → 加退選）。
def phase_from_rows(term, at, periods, published):
    """Every term, the public 115-1 term included, runs initial registration, allocation and then
    formal add/drop (teacher specification: students add and drop on the web and in English)."""
    by_kind = {period.kind: period for period in periods}
    initial, add_drop = by_kind.get('INITIAL'), by_kind.get('ADD_DROP')
    if not term.catalog_published_at or not initial or not add_drop:
        return 'UPCOMING'
    if at >= add_drop.ends_at:
        return 'CLOSED'
    if at < initial.starts_at:
        return 'UPCOMING'
    if at < initial.ends_at:
        return 'INITIAL'
    if not published:
        return 'AWAITING_ALLOCATION'
    if at < add_drop.starts_at:
        return 'RESULTS'
    return 'ADD_DROP'


# 學期的選課狀態（各時段起訖、目前階段、分發結果），給前端顯示。
def registration_status(db, term):
    periods = list(db.scalars(select(RegistrationPeriod).where(RegistrationPeriod.term_id == term.id).order_by(RegistrationPeriod.starts_at)))
    run = db.scalar(select(AllocationRun).where(AllocationRun.term_id == term.id))
    at = now(db)
    return {'term_id': term.id, 'phase': phase_from_rows(term, at, periods, run is not None), 'as_of': at,
            'periods': [{'kind': p.kind, 'starts_at': p.starts_at, 'ends_at': p.ends_at}
                        for p in periods],
            'published_at': run.published_at if run else None,
            'allocation': run_dict(run) if run else None}


# 取得學生在該學期的設定（含學分上限）。
def student_term(db, student_id, term_id, lock=False):
    stmt = select(StudentTerm).where(StudentTerm.student_id == student_id, StudentTerm.term_id == term_id)
    if lock:
        stmt = stmt.with_for_update()
    st = db.scalar(stmt.execution_options(populate_existing=True))
    if not st:
        raise DomainError(403, 'TERM_INELIGIBLE', '尚無此學期的修課資格。')
    return st


# 學生本學期所有「已選上」的紀錄。
def active_enrollments(db, student_id, term_id):
    return list(db.scalars(select(Enrollment).where(Enrollment.student_id == student_id, Enrollment.term_id == term_id, Enrollment.status == 'ENROLLED')))


# 我的課表。
def get_timetable(db, student_id, term_id):
    get_term(db, term_id)
    return timetable_snapshot(db, student_term(db, student_id, term_id))


# 課表內容：已選上的班別、待分發登記、總學分與上限。
def timetable_snapshot(db, st):
    # Read both statuses together so publishing cannot move a section between reads.
    enrolled = select(Enrollment.section_id, Enrollment.status).where(
        Enrollment.student_id == st.student_id, Enrollment.term_id == st.term_id, Enrollment.status == 'ENROLLED')
    pending = select(Application.section_id, Application.status).where(
        Application.student_id == st.student_id, Application.term_id == st.term_id, Application.status == 'PENDING')
    selections = db.execute(enrolled.union_all(pending)).all()
    enrolled_ids = {section_id for section_id, status in selections if status == 'ENROLLED'}
    sections = section_rows(db, list({section_id for section_id, _ in selections}))
    sections.sort(key=lambda section: (section['code'], section['section_no']))
    items = [section for section in sections if section['id'] in enrolled_ids]
    pending_items = [section for section in sections if section['id'] not in enrolled_ids]
    return {'items': items, 'pending_items': pending_items,
            'total_credits': sum((s['credits'] for s in items), Decimal('0.0')),
            'credit_limit': effective_credit_limit(st.credit_limit), 'as_of': now(db)}


# 從資料庫載入學生現況（初選期間也把待分發的登記算進去）。
def load_admission_state(db, st, term, *, include_pending=True):
    enrolled_ids = [row.section_id for row in active_enrollments(db, st.student_id, term.id)]
    pending_ids = list(db.scalars(select(Application.section_id).where(
        Application.student_id == st.student_id, Application.term_id == term.id,
        Application.status == 'PENDING',
    ))) if include_pending else []
    rows = {row['id']: row for row in section_rows(db, list(dict.fromkeys(enrolled_ids + pending_ids)))}
    passed_courses = set(db.scalars(select(CourseCompletion.course_id)
        .join(Term, Term.id == CourseCompletion.completed_term_id)
        .where(CourseCompletion.student_id == st.student_id, Term.end_date < term.start_date)))
    return AdmissionState([rows[sid] for sid in enrolled_ids], [rows[sid] for sid in pending_ids], passed_courses,
                          effective_credit_limit(st.credit_limit))


# 正式選課（加退選、分發）的資格檢查。
def admission_error(db, st, term, section):
    """Check a formal enrollment under the rules used by allocation and add/drop."""
    if section.term_id != term.id or not section.is_selectable:
        return 'SECTION_UNAVAILABLE', None
    baseline = load_admission_state(db, st, term, include_pending=False)
    return evaluate_admission(term.id, section_dict(db, section), baseline, 'ADD_DROP')


ELIGIBLE_MESSAGES = {
    'ADD_DROP': '目前符合加選條件，提交時仍須重新檢查。',
    'INITIAL': '目前符合初選登記條件，提交時仍須重新檢查；登記不代表選上，錄取以分發結果為準。',
}


# 初選登記的資格檢查：同樣規則，但把待分發登記算進去；名額不檢查（等分發時才決定），改檢查班別的初選登記人數上限。
def initial_admission_error(db, st, term, section):
    """Initial registration: the same checks with pending registrations counted (seats come at allocation)."""
    if section.term_id != term.id or not section.is_selectable:
        return 'SECTION_UNAVAILABLE', None
    return evaluate_admission(term.id, section_dict(db, section), load_admission_state(db, st, term, include_pending=True),
                              'INITIAL', keep_existing_pending=True)


# 「檢查目前選課條件」按鈕：回傳是否符合資格與原因。
def eligibility(db, student_id, term_id, section_id):
    term = get_term(db, term_id)
    st = student_term(db, student_id, term_id)
    section = get_section(db, term_id, section_id)
    at = now(db)
    current_phase = phase(db, term, at)
    if current_phase == 'ADD_DROP':
        code, details = admission_error(db, st, term, section)
    elif current_phase == 'INITIAL':
        code, details = initial_admission_error(db, st, term, section)
    else:
        code, details = 'REGISTRATION_CLOSED', None
    message = REASONS[code] if code else ELIGIBLE_MESSAGES[current_phase]
    return {'phase': current_phase, 'eligible': code is None, 'reason_code': code,
            'message': message, 'details': details, 'as_of': at}


# 寫一筆稽核紀錄。
def audit(db, actor_user_id, term_id, action, target_type, target_id, payload=None):
    event = AuditEvent(actor_user_id=actor_user_id, term_id=term_id, action=action,
                       target_type=target_type, target_id=target_id, payload=jsonable_encoder(payload or {}))
    db.add(event)
    db.flush()
    return event


# 初選登記的顯示資料（班別 + 狀態 + 原因）。
def application_dict(db, a):
    return {**section_dict(db, get_section(db, a.term_id, a.section_id)), 'application_id': a.id,
            'status': a.status, 'reason_code': a.reason_code, 'reason': REASONS.get(a.reason_code),
            'submitted_at': a.submitted_at, 'decided_at': a.decided_at}


# 學生本學期所有初選登記。
def applications(db, student_id, term_id):
    get_term(db, term_id)
    student_term(db, student_id, term_id)
    rows = list(db.scalars(select(Application).where(
        Application.student_id == student_id, Application.term_id == term_id, Application.status != 'CANCELLED',
    ).order_by(Application.submitted_at)))
    sections = {s['id']: s for s in section_rows(db, [a.section_id for a in rows])}
    return {'items': [{**sections[a.section_id], 'application_id': a.id, 'status': a.status,
                       'reason_code': a.reason_code, 'reason': REASONS.get(a.reason_code),
                       'submitted_at': a.submitted_at, 'decided_at': a.decided_at} for a in rows], 'as_of': now(db)}


# 提交（或保留）一筆初選登記（待分發）。
def apply(db, student_id, term_id, section_id, actor_user_id, *, channel=None, extra=None):
    """Submit (or keep) the student's PENDING initial registration for one section."""
    term = get_term(db, term_id, 'share')
    st = student_term(db, student_id, term_id, True)
    section = get_section(db, term_id, section_id, True)
    if phase(db, term) != 'INITIAL':
        raise DomainError(409, 'REGISTRATION_CLOSED', REASONS['REGISTRATION_CLOSED'])
    if not section.is_selectable:
        raise DomainError(409, 'SECTION_UNAVAILABLE', REASONS['SECTION_UNAVAILABLE'])
    # Teacher specification: overlapping times and more than 18 credits are refused when the
    # student registers, not only at allocation. Pending registrations count like enrolled courses;
    # re-submitting the same section stays idempotent.
    code, details = initial_admission_error(db, st, term, section)
    if code:
        raise DomainError(409, code, REASONS[code], details)
    application = save_application(db, student_id, section, actor_user_id, now(db), channel=channel, extra=extra)
    return application_dict(db, application)


# 寫入（或重新啟用）一筆待分發的初選登記並寫稽核；同一門課已登記其他班時回 409。
def save_application(db, student_id, section, actor_user_id, at, plan_id=None, *, channel=None, extra=None):
    term_id, section_id = section.term_id, section.id
    pending = db.scalar(select(Application).where(Application.student_id == student_id, Application.term_id == term_id,
                                                   Application.course_id == section.course_id, Application.status == 'PENDING'))
    if pending:
        if pending.section_id == section_id:
            if plan_id:
                audit(db, actor_user_id, term_id, 'APPLICATION_CONFIRMED', 'application', pending.id,
                      {'section_id': section_id, 'plan_id': plan_id})
            return pending
        raise DomainError(409, 'APPLICATION_EXISTS', '已登記同課程的其他班別，請先取消。')
    a = db.scalar(select(Application).where(Application.student_id == student_id, Application.term_id == term_id, Application.section_id == section_id))
    if a:
        a.status, a.submitted_at, a.decided_at, a.reason_code, a.allocation_run_id = 'PENDING', at, None, None, None
    else:
        a = Application(student_id=student_id, term_id=term_id, course_id=section.course_id, section_id=section_id,
                        status='PENDING', submitted_at=at)
        db.add(a)
    db.flush()
    payload = None
    if plan_id or channel:
        payload = {'section_id': section_id, **({'plan_id': plan_id} if plan_id else {}),
                   **({'channel': channel} if channel else {}), **(extra or {})}
    audit(db, actor_user_id, term_id, 'APPLICATION_SUBMITTED', 'application', a.id, payload)
    return a


# 取消一筆待分發的初選登記；沒有時回 None。
def cancel_application(db, student_id, term_id, section_id, actor_user_id, *, channel=None, extra=None):
    """Cancel the student's PENDING application for a section; returns its ID, or None if there was none."""
    term = get_term(db, term_id, 'share')
    student_term(db, student_id, term_id, True)
    get_section(db, term_id, section_id, True)
    if phase(db, term) != 'INITIAL':
        raise DomainError(409, 'REGISTRATION_CLOSED', REASONS['REGISTRATION_CLOSED'])
    a = db.scalar(select(Application).where(Application.student_id == student_id, Application.term_id == term_id, Application.section_id == section_id, Application.status == 'PENDING'))
    if a:
        a.status = 'CANCELLED'
        payload = {'section_id': section_id, 'channel': channel, **(extra or {})} if channel else None
        audit(db, actor_user_id, term_id, 'APPLICATION_CANCELLED', 'application', a.id, payload)
        return a.id
    return None


# 新增正式選課紀錄；同一班曾有紀錄（例如退選過）就改回 ENROLLED。
def enroll(db, student_id, term_id, section, source):
    e = db.scalar(select(Enrollment).where(Enrollment.student_id == student_id, Enrollment.term_id == term_id, Enrollment.section_id == section.id))
    if e:
        e.status, e.source, e.updated_at = 'ENROLLED', source, now(db)
    else:
        e = Enrollment(student_id=student_id, term_id=term_id, course_id=section.course_id,
                       section_id=section.id, status='ENROLLED', source=source)
        db.add(e)
    db.flush()
    return e


# 分發錄取：初選待分發時登錄的成績，在同一交易轉成這筆正式選課的成績。
def carry_application_grade(db, application, enrollment, actor_user_id):
    pending = db.get(ApplicationGrade, application.id)
    if pending is None:
        return
    grade = db.get(Grade, enrollment.id)
    if grade is None:
        db.add(Grade(enrollment_id=enrollment.id, score=pending.score, graded_by_user_id=pending.graded_by_user_id,
                     created_at=pending.created_at, updated_at=pending.updated_at))
    else:  # an earlier, dropped enrollment of the same section had a grade
        grade.score, grade.graded_by_user_id, grade.updated_at = pending.score, pending.graded_by_user_id, now(db)
    db.delete(pending)
    db.flush()
    audit(db, actor_user_id, enrollment.term_id, 'GRADE_CARRIED_OVER', 'enrollment', enrollment.id,
          {'application_id': application.id, 'section_id': enrollment.section_id, 'student_id': enrollment.student_id,
           'score': str(pending.score)})


# 請求內容的雜湊（方法 + 路徑 + 內容），判斷重送是不是同一個請求。
def request_fingerprint(method, path, body):
    payload = {'method': method, 'path': path, 'body': body}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


# 同一個 Idempotency-Key 已處理過：內容相同就回傳上次結果；內容不同回 409。
def replay_response(db, student_id, term_id, request_key, fingerprint):
    old = db.get(IdempotencyKey, (student_id, term_id, request_key))
    if not old:
        return None
    if old.request_fingerprint != fingerprint:
        raise DomainError(409, 'IDEMPOTENCY_KEY_REUSED', '此重送鍵已用於另一個請求。')
    return old.response_status, old.response_body


# 保存這次的回應，供之後重送時使用。
def record_response(db, student_id, term_id, request_key, fingerprint, status, body):
    db.add(IdempotencyKey(student_id=student_id, term_id=term_id, request_key=request_key,
                          request_fingerprint=fingerprint, response_status=status, response_body=body))


# 「寄送課表」：把課表信排入寄送佇列。
def queue_timetable_email(db, student_id, term_id, user_id, request_key):
    term = get_term(db, term_id, 'share')
    st = student_term(db, student_id, term_id, True)
    fingerprint = request_fingerprint('POST', f'/api/v1/me/terms/{term_id}/timetable/email', {})
    replay = replay_response(db, student_id, term_id, request_key, fingerprint)
    if replay is not None:
        return replay

    timetable = timetable_snapshot(db, st)
    fields = ('code', 'title', 'section_no', 'credits', 'meetings')
    payload = {group: [{field: section[field] for field in fields} for section in timetable[group]]
               for group in ('items', 'pending_items')}
    payload.update(term_code=term.code, total_credits=timetable['total_credits'],
                   credit_limit=timetable['credit_limit'], url='/timetable?' + urlencode({'term': term_id}))
    notification_id = str(uuid4())
    db.add(NotificationOutbox(id=notification_id, event_key=f'timetable:{notification_id}', term_id=term_id,
                              recipient_user_id=user_id, type='TIMETABLE', payload=jsonable_encoder(payload)))
    # deliverable 為 false：帳號信箱是 @example.test 這類測試信箱，又沒有展示信箱可改寄，這封信不會寄出。
    body = {'notification_id': notification_id, 'deliverable': recipient(db.get(User, user_id).email) is not None}
    record_response(db, student_id, term_id, request_key, fingerprint, 201, body)
    return 201, body


# 加選 / 退選的稽核紀錄（含來源：網頁、英文助理、中文助理、語音）。
def audit_enrollment(db, actor_user_id, enrollment, action, plan_id=None, *, channel=None, extra=None):
    payload = {'section_id': enrollment.section_id, 'source': 'ADD_DROP', **(extra or {})}
    if plan_id:
        payload['plan_id'] = plan_id
    if channel:
        payload['channel'] = channel
    return audit(db, actor_user_id, enrollment.term_id, action, 'enrollment', enrollment.id, payload)


# 學生本學期已選上的總學分。
def enrolled_credits(db, student_id, term_id):
    return db.scalar(select(func.coalesce(func.sum(Section.credits), Decimal('0.0')))
        .join(Enrollment, Enrollment.section_id == Section.id).where(
            Enrollment.student_id == student_id, Enrollment.term_id == term_id,
            Enrollment.status == 'ENROLLED'))


# 在同一個加選交易內排入 Gmail 確認信（老師需求 T-03）：選課成功才會寄，失敗就一起回滾。
def queue_registration_confirmation(db, term, student_id, sections, operation, operation_id, *, credit_limit,
                                    submitted_at, channel=None):
    """Add the Gmail confirmation event in the caller's enrollment transaction (FR-24).

    One event per successful operation: a single add, one confirmed draft, or one
    allocation batch for a student. Replays reuse the committed response instead.
    """
    student = db.get(Student, student_id)
    fields = ('code', 'title', 'section_no', 'credits', 'school_name', 'department_name', 'meetings')
    # 信裡附上這次操作之後的完整課表（同一交易、寫入之後才擷取，所以已包含這次加選的課）。
    timetable = timetable_snapshot(db, db.get(StudentTerm, (student_id, term.id)))
    snapshot = ('code', 'title', 'section_no', 'credits', 'meetings')
    payload = {'term_code': term.code, 'operation': operation, 'channel': channel,
               'student_name': student.name, 'student_no': student.student_no,
               'items': [{**{field: section[field] for field in fields}, 'credits': str(section['credits'])}
                         for section in sections],
               'timetable': {group: [{**{field: section[field] for field in snapshot}, 'credits': str(section['credits'])}
                                     for section in timetable[group]] for group in ('items', 'pending_items')},
               'total_credits': str(enrolled_credits(db, student_id, term.id)),
               'credit_limit': str(effective_credit_limit(credit_limit)), 'submitted_at': submitted_at,
               'url': '/timetable?' + urlencode({'term': term.id})}
    notification_id = str(uuid4())
    db.add(NotificationOutbox(
        id=notification_id, term_id=term.id, recipient_user_id=student.user_id, type=CONFIRMATION_TYPE,
        event_key=f'registration-confirmation:{student_id}:{term.id}:{operation.lower()}:{operation_id}',
        payload=jsonable_encoder(payload)))
    db.flush()
    return notification_id


# 鎖住班別並確認目前是加退選期間。
def lock_add_drop_section(db, term, section_id):
    section = get_section(db, term.id, section_id, True)
    registration = registration_status(db, term)
    if registration['phase'] != 'ADD_DROP':
        raise DomainError(409, 'REGISTRATION_CLOSED', REASONS['REGISTRATION_CLOSED'],
                          {'registration': registration, 'section_id': section_id})
    return section


# 加選 / 退選的結果（選課紀錄、剩餘名額、總學分、確認信 ID）。
class EnrollmentResult(NamedTuple):
    enrollment: Enrollment
    section: dict
    total_credits: Decimal
    notification_id: str | None


# ★ 唯一的加選路徑：網頁、英文 Agent、中文指令都呼叫這裡（老師需求 T-02、T-11、T-13）。
def add_enrollment(db, term, st, section_id, actor_user_id, *, channel=None, extra=None):
    """The single add path shared by the web, the English agent and Chinese commands."""
    section = lock_add_drop_section(db, term, section_id)
    code, details = admission_error(db, st, term, section)
    if code:
        raise DomainError(409, code, REASONS[code], details)
    enrollment = enroll(db, st.student_id, term.id, section, 'ADD_DROP')
    event = audit_enrollment(db, actor_user_id, enrollment, 'ENROLLED', channel=channel, extra=extra)
    details = section_dict(db, section)
    notification_id = queue_registration_confirmation(
        db, term, st.student_id, [details], 'ADD', event.id, credit_limit=st.credit_limit,
        submitted_at=now(db), channel=channel or 'WEB')
    return EnrollmentResult(enrollment, details, enrolled_credits(db, st.student_id, term.id), notification_id)


# ★ 退選：把已選上的課改為 DROPPED（退選不寄確認信）。
def drop_enrollment(db, term, st, section_id, actor_user_id, *, channel=None, extra=None):
    """Drop the student's active enrollment. Drops never queue a confirmation email."""
    section = lock_add_drop_section(db, term, section_id)
    enrollment = db.scalar(select(Enrollment).where(
        Enrollment.student_id == st.student_id, Enrollment.term_id == term.id,
        Enrollment.section_id == section_id, Enrollment.status == 'ENROLLED'))
    if not enrollment:
        raise DomainError(404, 'ENROLLMENT_NOT_FOUND', '找不到此班別的有效選課。')
    enrollment.status, enrollment.updated_at = 'DROPPED', now(db)
    db.flush()
    audit_enrollment(db, actor_user_id, enrollment, 'DROPPED', channel=channel, extra=extra)
    return EnrollmentResult(enrollment, section_dict(db, section), enrolled_credits(db, st.student_id, term.id), None)


# 學期和學生學期先加鎖，重送檢查與選課異動在同一個交易內完成。
def enrollment_change(db, student_id, term_id, section_id, actor_user_id, request_key, method, path):
    term = get_term(db, term_id, 'share')
    st = student_term(db, student_id, term_id, True)
    fingerprint = request_fingerprint(method, path, {'section_id': section_id} if method == 'POST' else {})
    replay = replay_response(db, student_id, term_id, request_key, fingerprint)
    if replay is not None:
        return replay
    if method == 'POST':
        e, details, total_credits, notification_id = add_enrollment(db, term, st, section_id, actor_user_id)
        status = 201
        body = jsonable_encoder({'enrollment': {'id': e.id, 'section_id': section_id, 'status': e.status, 'source': e.source},
                                  'remaining': details['remaining'], 'total_credits': total_credits,
                                  'credit_limit': effective_credit_limit(st.credit_limit),
                                  'notification_id': notification_id, 'as_of': now(db)})
    else:
        drop_enrollment(db, term, st, section_id, actor_user_id)
        status, body = 204, None
    record_response(db, student_id, term_id, request_key, fingerprint, status, body)
    db.flush()
    return status, body


# 確認試排草案：選定的班別重新檢查資格後一次送出，任一班失敗就整批回滾。
def confirm_selection_plan(db, student_id, term_id, plan_id, section_ids, actor_user_id, request_key):
    """Revalidate and submit the selected part of an owned draft atomically."""
    try:
        term = get_term(db, term_id, 'share')
        st = student_term(db, student_id, term_id, True)
    except DomainError as error:
        if error.code in ('TERM_NOT_FOUND', 'TERM_INELIGIBLE'):
            raise DomainError(404, 'PLAN_NOT_FOUND', '找不到此學期的本人試排。') from None
        raise
    plan = db.scalar(select(SelectionPlan).where(
        SelectionPlan.id == plan_id, SelectionPlan.student_id == student_id, SelectionPlan.term_id == term_id,
    ).with_for_update().execution_options(populate_existing=True))
    if plan is None:
        raise DomainError(404, 'PLAN_NOT_FOUND', '找不到此學期的本人試排。')

    ordered_ids = sorted(section_ids)
    path = f'/api/v1/me/terms/{term_id}/selection-plans/{plan_id}/confirm'
    fingerprint = request_fingerprint('POST', path, {'section_ids': ordered_ids})
    replay = replay_response(db, student_id, term_id, request_key, fingerprint)
    if replay is not None:
        return replay
    if plan.status == 'SUBMITTED':
        raise DomainError(409, 'PLAN_ALREADY_SUBMITTED', '這份試排已確認。')
    items = list(db.scalars(select(SelectionPlanItem).where(
        SelectionPlanItem.plan_id == plan_id, SelectionPlanItem.section_id.in_(ordered_ids),
    ).order_by(SelectionPlanItem.position)))
    if len(items) != len(ordered_ids):
        raise DomainError(409, 'PLAN_SELECTION_MISMATCH', '只能確認試排中的班別。')

    # Lock in one consistent order across students. Validate and reply in plan order.
    sections = {section_id: get_section(db, term_id, section_id, True) for section_id in ordered_ids}
    at = now(db)
    current_phase = phase(db, term, at)
    if current_phase not in ('INITIAL', 'ADD_DROP'):
        raise DomainError(409, 'REGISTRATION_CLOSED', REASONS['REGISTRATION_CLOSED'])
    if current_phase != plan.phase or at >= plan.expires_at:
        raise DomainError(409, 'PLAN_EXPIRED', '試排已過期或選課階段已切換，請重新試排。')

    baseline = load_admission_state(db, st, term, include_pending=(current_phase == 'INITIAL'))
    details_by_id = {row['id']: row for row in section_rows(db, ordered_ids)}
    validated = []
    for item in items:
        details = details_by_id[item.section_id]
        code, details_error = evaluate_admission(
            term_id, details, baseline, current_phase, validated, keep_existing_pending=True,
        )
        if code:
            raise DomainError(409, code, REASONS[code], {'section_id': item.section_id, **(details_error or {})})
        validated.append(details)

    results = []
    for details in validated:
        section = sections[details['id']]
        if current_phase == 'INITIAL':
            application = save_application(db, student_id, section, actor_user_id, at, plan_id)
            status = application.status
        else:
            enrollment = enroll(db, student_id, term_id, section, 'ADD_DROP')
            audit_enrollment(db, actor_user_id, enrollment, 'ENROLLED', plan_id)
            status = enrollment.status
        results.append({'section_id': section.id, 'status': status})

    plan.status, plan.confirmed_at = 'SUBMITTED', at
    body = {'plan_id': plan_id, 'phase': current_phase, 'items': results, 'submitted_at': at}
    if current_phase == 'ADD_DROP':
        # One confirmation email for one successful draft; pending initial registrations get none.
        body['notification_id'] = queue_registration_confirmation(
            db, term, student_id, section_rows(db, [row['id'] for row in validated]), 'PLAN', plan_id,
            credit_limit=st.credit_limit, submitted_at=at, channel='SELECTION_PLAN')
    body = jsonable_encoder(body)
    record_response(db, student_id, term_id, request_key, fingerprint, 200, body)
    db.flush()
    return 200, body


# 分發結果的顯示資料。
def run_dict(run):
    return {'run_id': run.id, 'published_at': run.published_at.astimezone(timezone.utc), 'accepted_count': run.accepted_count, 'rejected_count': run.rejected_count}


# ★ 初選分發：初選截止後，依 SHA-256（種子 + 學生 + 班別）的固定順序逐筆檢查，錄取者寫入正式選課並寄通知。
def allocate(db, term_id, actor_user_id):
    term = get_term(db, term_id, 'update')
    previous = db.scalar(select(AllocationRun).where(AllocationRun.term_id == term_id))
    if previous:
        return run_dict(previous)
    initial = db.get(RegistrationPeriod, (term_id, 'INITIAL'))
    if not initial or now(db) < initial.ends_at:
        raise DomainError(409, 'ALLOCATION_NOT_READY', '初選尚未截止。')
    pending = list(db.scalars(select(Application).where(Application.term_id == term_id, Application.status == 'PENDING')))
    # 用 SHA-256 雜湊決定處理順序：固定種子 → 結果可重現，也不會因登記先後而不公平
    pending.sort(key=lambda a: (hashlib.sha256(f'v1|{term.allocation_seed}|{a.student_id}|{a.section_id}'.encode('utf-8')).hexdigest(), a.student_id, a.section_id))
    run = AllocationRun(term_id=term_id, algorithm_version='v1', seed=term.allocation_seed, published_at=now(db), accepted_count=0, rejected_count=0)
    db.add(run)
    db.flush()
    summaries = {}
    for a in pending:
        st = student_term(db, a.student_id, term_id, True)
        section = get_section(db, term_id, a.section_id, True)
        # 逐筆用和加退選相同的規則檢查，通過就錄取
        code, _ = admission_error(db, st, term, section)
        a.status, a.reason_code, a.decided_at, a.allocation_run_id = ('REJECTED' if code else 'ACCEPTED'), code, now(db), run.id
        if code:
            run.rejected_count += 1
        else:
            run.accepted_count += 1
            carry_application_grade(db, a, enroll(db, a.student_id, term_id, section, 'INITIAL'), actor_user_id)
        course = db.get(Course, section.course_id)
        summaries.setdefault(a.student_id, []).append({'section_id': a.section_id, 'code': course.code, 'title': course.title,
                                                       'status': a.status, 'reason': REASONS.get(code)})
        db.flush()
    # 每位學生一封分發結果通知；有錄取的另外寄選課確認信
    for sid, results in summaries.items():
        student = db.get(Student, sid)
        db.add(NotificationOutbox(event_key=f'allocation:{run.id}:{sid}', term_id=term_id, recipient_user_id=student.user_id,
                                  type='ALLOCATION', payload={'term_code': term.code, 'run_id': run.id, 'results': results,
                                  'url': '/applications?' + urlencode({'term': term_id})}))
        accepted = [result['section_id'] for result in results if result['status'] == 'ACCEPTED']
        if accepted:
            # Students with at least one admission get one confirmation for this allocation batch.
            queue_registration_confirmation(db, term, sid, section_rows(db, accepted), 'ALLOCATION', run.id,
                                            credit_limit=student_term(db, sid, term_id).credit_limit,
                                            submitted_at=now(db), channel='ALLOCATION')
    # Use the actual final publication instant; all result rows become visible together at commit.
    run.published_at = now(db)
    audit(db, actor_user_id, term_id, 'ALLOCATION_PUBLISHED', 'allocation_run', run.id, run_dict(run))
    db.flush()
    return run_dict(run)
