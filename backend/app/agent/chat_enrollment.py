"""Resolve explicit student commands, then submit through the common enrollment service."""
# 【檔案用途】中文「明確」加退選指令，例如「我要加選 CS101 A 班」「幫我取消登記 EE101」。
#   解析指令 → 找到唯一班別 → 呼叫和網頁相同的選課服務（services/registration.py）。
#   有多個班別符合時，回傳候選清單讓學生按一下選擇。
# 【呼叫者】agent/chat.py 的 handle_chat()

import hashlib
import re
import time
from dataclasses import dataclass
from unicodedata import normalize
from urllib.parse import urlencode

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from ..services import registration as reg
from ..core.catalog_data import department_names, normalize_name, school_prefix
from .chat_sources import source
from ..core.db import SessionLocal
from ..core.errors import DomainError
from ..core.models import Application, Course, CourseAlias, Department, Enrollment, School, Section


COMMAND = re.compile(
    r'^(?:我(?:要|想(?:要)?)|請(?:幫我)?|幫我|麻煩(?:幫我)?)\s*'
    # Speech transcripts often put an ideographic comma right after the verb: 「我想要加選、CS101 A 班」.
    r'(?P<action>加選|登記初選|初選登記|登記)\s*[:,、]?\s*(?P<target>.*)$'
)
# Drop during add/drop, or cancel a pending initial registration. Like additions, the student must
# state the request (我要／我想／請／幫我／麻煩) and name one course.
DROP_COMMAND = re.compile(
    r'^(?:我(?:要|想(?:要)?)|請(?:幫我)?|幫我|麻煩(?:幫我)?)\s*'
    r'(?P<action>取消初選登記|取消登記|取消選課|退選|退掉|取消)\s*[:,、]?\s*(?P<target>.*)$'
)
DROP_SUFFIX = re.compile(r'(?:的)?(?:初選登記|登記|選課|這門課)$')
# Two course codes in one command ("CS101 和 CS102") mean two courses; titles may contain 和 themselves.
COURSE_CODE = re.compile(r'[a-z]{2,6}(?:-[a-z]{2,6})*-?\d{3}')
AMBIGUOUS = re.compile(r'["\'「」『』“”‘’?,，、;；\n]|(?:可以|能不能|可不可以|是否|不要|不用|不想|不必|別加選|取消|退選|和幫我|以及|然後|還有)|(?:嗎|呢|好嗎|行嗎)$')
UNSPECIFIED_COURSE = {'這個', '這門課', '這門', '那門課', '那門', '該課', '它', '我的課', '我的課程'}
# Accept a separated class number or the common unseparated "A班" or "01班". Speech
# transcripts may also put a space before 班 ("CS101 A 班").
CLASS_NUMBER = re.compile(r'(?:第([^第()]{1,32})班|班號\s*([a-z0-9_-]{1,32})|[\s(]+([a-z0-9_-]{1,32})\s*班\)?|([a-z]|\d{1,8})\s*班)$')


# 解析後的指令：動作（加選 / 退選 / 取消登記）、課號或課名、班別。
@dataclass(frozen=True)
class Command:
    target: str
    school_code: str | None
    section_no: str | None
    initial_only: bool
    operation: str = 'add'  # 'add' or 'drop' (退選 during add/drop, 取消登記 during initial registration)
    choose_own: bool = False


# 用正規表示式判斷訊息是不是明確的加退選指令；不是就回 None，交給一般助理處理。
def parse_command(message):
    normalized = normalize('NFKC', message).casefold().strip().rstrip('。.!！ ')
    match = COMMAND.fullmatch(normalized)
    operation = 'add'
    if not match:
        match = DROP_COMMAND.fullmatch(normalized)
        if not match:
            return None
        operation = 'drop'
    target = match['target'].strip()
    if operation == 'drop':
        target = DROP_SUFFIX.sub('', target).strip()
    initial_only = operation == 'add' and match['action'] != '加選'
    if not target or target in UNSPECIFIED_COURSE:
        return Command('', None, None, initial_only, operation, choose_own=operation == 'drop')
    if AMBIGUOUS.search(target) or len(COURSE_CODE.findall(target)) > 1:
        return Command('', None, None, initial_only, operation)

    class_number = CLASS_NUMBER.search(target)
    number = None
    if class_number:
        raw_number = next(value for value in class_number.groups() if value is not None)
        prefix = target[:class_number.start()].rstrip(' (')
        # The digits at the end of a course code belong to that code.
        if prefix and not prefix.endswith('-'):
            target, number = prefix, normalize_name(raw_number)
    target, school = school_prefix(normalize_name(target))
    return Command(target, school, number, initial_only, operation)


# 計算這次請求的指紋（學期 + 管道 + 內容雜湊 + 班別），用於 Idempotency-Key 防止重複送出。
def fingerprint(term_id, channel, content, section_id=None):
    path = '/api/v1/chat/voice' if channel == 'CHAT_VOICE' else '/api/v1/chat'
    return reg.request_fingerprint('POST', path, {
        'term_id': term_id, 'sha256': hashlib.sha256(content).hexdigest(), 'section_id': section_id,
    })


# 同一個 Idempotency-Key 已處理過時，直接回傳上次的結果（重送不會重複選課）。
def existing_response(user, term_id, request_key, digest):
    if term_id and request_key:
        with SessionLocal() as db:
            reg.get_term(db, term_id)
            replay = reg.replay_response(db, user['student_id'], term_id, request_key, digest)
            if replay is not None:
                return replay[1]
    return None


# 依課號 / 課名 / 班別找出本學期符合的班別。
def section_matches(db, term, command):
    stmt = (select(Section.id, Section.section_no, Course, Department, School.code)
            .join(Course, Course.id == Section.course_id)
            .join(Department, Department.id == Course.department_id)
            .join(School, School.id == Department.school_id)
            .where(Section.term_id == term.id).order_by(Course.code, Section.section_no, Section.id))
    if command.school_code:
        stmt = stmt.where(School.code == command.school_code)
    rows = db.execute(stmt).all()
    # A recognized prefix is a constraint, even if it leaves zero matching courses.
    all_departments = db.execute(select(Department, School.code).join(School, School.id == Department.school_id)).all()
    qualifiers = {name for dept, school in all_departments for name in department_names(dept.code, dept.name, school)
                  if name.endswith(('系', '所', '班'))}
    qualifier = next((name for name in sorted(qualifiers, key=lambda name: (-len(name), name))
                      if command.target.startswith(name) and command.target != name), None)
    target = command.target[len(qualifier):].removeprefix('的') if qualifier else command.target
    if not target:
        return [], []
    known_aliases = set(db.scalars(select(CourseAlias.course_id).where(CourseAlias.normalized_alias == target)))
    alias_matches = set(db.scalars(select(CourseAlias.course_id).where(
        CourseAlias.normalized_alias.contains(target, autoescape=True))))
    exact, partial = [], []
    for section_id, number, course, department, school in rows:
        if qualifier and qualifier not in department_names(department.code, department.name, school):
            continue
        normalized_number = normalize_name(number)
        if command.section_no is not None and normalized_number != command.section_no:
            if not (normalized_number.isdecimal() and command.section_no.isdecimal()
                    and int(normalized_number) == int(command.section_no)):
                continue
        code, title = normalize_name(course.code), normalize_name(course.title)
        if target in (code, title) or course.id in known_aliases:
            exact.append(section_id)
        elif target in code or target in title or course.id in alias_matches:
            partial.append(section_id)
    return exact, partial


# 找不到或找到多個班別時，回傳「請選擇班別」的回覆與候選清單。
def resolve_choice(exact, partial, selected):
    """Only one exact match can be submitted without an explicit section selection."""
    candidates = exact or partial
    if selected is not None:
        if selected not in candidates[:5]:
            raise DomainError(409, 'CHAT_CHOICE_INVALID', '班別已變動，請重新查詢並選擇。')
        return selected
    return exact[0] if len(exact) == 1 else None


def clarification(db, message, request_id, term=None, choices=None, choice_action=None, sources=None):
    result = {'mode': 'clarify', 'language': 'zh', 'answer': message, 'request_id': request_id, 'as_of': reg.now(db),
              'sources': sources or [source(term.id if term else None,
                                            title='選擇學期並查課' if term is None else '課程查詢')]}
    if choice_action:
        result['choice_action'] = choice_action
    if choices is not None:
        registration = reg.registration_status(db, term)
        result.update(
            choices=[{**{key: row[key] for key in (
                'id', 'code', 'title', 'school_code', 'school_name', 'department_name', 'section_no',
                'meetings', 'remaining', 'is_selectable', 'credits', 'instructor_name',
            )}, 'section_id': row['id']} for row in reg.section_rows(db, choices[:5])],
            choice_total=len(choices), registration=registration,
        )
    return result


# 執行指令的主流程：檢查階段 → 找班別 → 加選 / 初選登記 / 退選 / 取消登記；結果與重送紀錄在同一交易中保存。
def handle_command(user, command, term_id, request_key, digest, request_id, channel, selected_section=None, deadline=None):
    """The transaction persists both the result and its replay record."""
    try:
        with SessionLocal.begin() as db:
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError
            db.execute(text("SET LOCAL lock_timeout = '2s'"))
            db.execute(text("SET LOCAL statement_timeout = '2s'"))
            if term_id is None:
                return clarification(db, '請先選擇學期。', request_id)
            term = reg.get_term(db, term_id, 'share')
            if not command.target and not command.choose_own:
                return clarification(db, '請一次指定一門課，提供完整課名或課號。' + (
                    '例如「我要退選 CS101 A 班」或「幫我取消登記資料庫設計」。' if command.operation == 'drop' else ''),
                    request_id, term)
            if not request_key:
                raise DomainError(422, 'IDEMPOTENCY_KEY_REQUIRED', '直接加選或退選需要 Idempotency-Key。')
            st = reg.student_term(db, user['student_id'], term_id, True)
            replay = reg.replay_response(db, st.student_id, term_id, request_key, digest)
            if replay is not None:
                return replay[1]

            phase = reg.phase(db, term)
            if command.operation == 'drop':
                response = drop_or_cancel(db, user, st, term, phase, command, request_id, channel, selected_section)
                if response.get('mode') == 'drop_course':
                    reg.record_response(db, st.student_id, term_id, request_key, digest, 200, response)
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError
                return response
            if command.initial_only and phase != 'INITIAL':
                raise DomainError(409, 'REGISTRATION_CLOSED', '目前未開放初選登記。', {
                    'registration': reg.registration_status(db, term), 'sources': [source(term_id)],
                })

            exact, partial = section_matches(db, term, command)
            candidates = exact or partial
            section_id = resolve_choice(exact, partial, selected_section)
            if phase == 'INITIAL' and section_id is not None:
                # Like a drop or cancellation, one exact match is registered at once (pending allocation).
                response = register_initial(db, user, st, term, section_id, request_id, channel)
                reg.record_response(db, st.student_id, term_id, request_key, digest, 200, response)
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError
                return response
            if phase == 'INITIAL' and candidates:
                return clarification(db, ('目前是初選，找到多個符合的班別，請選擇要登記的一班。' if len(candidates) > 1 else
                                          '目前是初選，請確認要登記的班別。'), request_id, term, candidates,
                                     choice_action='apply')
            if section_id is None:
                message = ('找到多個同名班別，請選擇校系及班號。' if len(exact) > 1 else
                           '請從搜尋結果指定完整班別。' if partial else '這個學期查不到符合指令的班別。')
                return clarification(db, message, request_id, term, candidates, choice_action='add' if candidates else None)

            try:
                enrollment, section, credits, notification_id = reg.add_enrollment(
                    db, term, st, section_id, user['id'], channel=channel)
            except DomainError as error:
                details = {**(error.details or {}), 'section_id': section_id,
                           'sources': [source(term_id, section_id, '查看班別與選課入口')]}
                raise DomainError(error.status, error.code, error.message, details) from None
            submitted_at = reg.now(db)
            description = f'{section["school_name"]} {section["department_name"]} 的 {section["title"]} {section["section_no"]} 班'
            response = jsonable_encoder({
                'mode': 'add_course', 'language': 'zh', 'answer': f'已加選 {description}。選課確認信已排入寄送。', 'as_of': submitted_at, 'request_id': request_id,
                'sources': [source(term_id, section_id, section['title']),
                            source(term_id, title='我的課表', url='/timetable?' + urlencode({'term': term_id}))],
                'action': {
                    'status': 'ENROLLED', 'term_id': term_id, 'enrollment_id': enrollment.id, 'section_id': section_id,
                    'school_code': section['school_code'], 'school_name': section['school_name'],
                    'department_name': section['department_name'], 'course_title': section['title'],
                    'section_no': section['section_no'], 'total_credits': str(credits),
                    'remaining': section['remaining'], 'submitted_at': submitted_at,
                    'course_code': section['code'], 'notification_id': notification_id,
                },
                **({'transcript': f'我要加選 {description}', 'transcript_status': 'CLEAR'} if channel == 'CHAT_VOICE' else {}),
            })
            reg.record_response(db, st.student_id, term_id, request_key, digest, 200, response)
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError
            return response
    except DBAPIError as error:
        if getattr(error.orig, 'sqlstate', None) not in ('55P03', '57014'):
            raise
        raise DomainError(503, 'ENROLLMENT_BUSY', '選課服務正在處理其他請求，請重送同一操作。') from None


# 初選期間的「加選」= 提交初選登記（待分發），和網頁走同一個服務。
def register_initial(db, user, st, term, section_id, request_id, channel):
    """Submit an initial registration through the same service as the web page."""
    term_id = term.id
    try:
        application = reg.apply(db, st.student_id, term_id, section_id, user['id'], channel=channel)
    except DomainError as error:
        details = {**(error.details or {}), 'section_id': section_id,
                   'sources': [source(term_id, section_id, '查看班別與選課入口')]}
        raise DomainError(error.status, error.code, error.message, details) from None
    submitted_at = reg.now(db)
    description = (f'{application["school_name"]} {application["department_name"]} 的 '
                   f'{application["title"]} {application["section_no"]} 班')
    return jsonable_encoder({
        'mode': 'add_course', 'language': 'zh', 'as_of': submitted_at, 'request_id': request_id,
        'answer': f'已登記初選 {description}，目前為待分發。初選截止後依分發結果公布，錄取才會成為正式選課；'
                  '截止前可以取消登記。',
        'sources': [source(term_id, section_id, application['title']),
                    source(term_id, title='我的選課', url='/applications?' + urlencode({'term': term_id}))],
        'action': {
            'status': 'PENDING', 'term_id': term_id, 'enrollment_id': None,
            'application_id': application['application_id'], 'section_id': section_id,
            'school_code': application['school_code'], 'school_name': application['school_name'],
            'department_name': application['department_name'], 'course_title': application['title'],
            'section_no': application['section_no'],
            'total_credits': str(reg.enrolled_credits(db, st.student_id, term_id)),
            'remaining': application['remaining'], 'submitted_at': submitted_at,
            'course_code': application['code'], 'notification_id': None,
        },
        **({'transcript': f'我要登記初選 {description}', 'transcript_status': 'CLEAR'} if channel == 'CHAT_VOICE' else {}),
    })

# 退選 / 取消時，只在學生「自己」已選上或已登記的班別中找。
def own_candidates(db, st, term, command, phase):
    """Sections matching the command among the student's own ENROLLED (add/drop) or PENDING (initial) rows."""
    if phase == 'ADD_DROP':
        owned = set(db.scalars(select(Enrollment.section_id).where(
            Enrollment.student_id == st.student_id, Enrollment.term_id == term.id, Enrollment.status == 'ENROLLED')))
    else:
        owned = set(db.scalars(select(Application.section_id).where(
            Application.student_id == st.student_id, Application.term_id == term.id, Application.status == 'PENDING')))
    if command.choose_own:
        return [], sorted(owned)
    exact, partial = section_matches(db, term, command)
    return [s for s in exact if s in owned], [s for s in partial if s in owned]


# 加退選期間「退選」已選上的課；初選期間「取消登記」待分發的申請。
def drop_or_cancel(db, user, st, term, phase, command, request_id, channel, selected_section):
    """退選 an enrolled section during add/drop, or 取消登記 a pending application during initial registration.

    Only a single exact match is changed directly; partial or several matches are listed for the
    student to pick, and a picked section must still be one of the student's own rows.
    """
    term_id = term.id
    if phase not in ('ADD_DROP', 'INITIAL'):
        raise DomainError(409, 'REGISTRATION_CLOSED', '目前不在可退選或取消登記的期間。', {
            'registration': reg.registration_status(db, term), 'sources': [source(term_id)]})
    adding_period = phase == 'ADD_DROP'
    exact, partial = own_candidates(db, st, term, command, phase)
    candidates = exact or partial
    timetable = source(term_id, title='我的課表' if adding_period else '我的選課',
                       url=('/timetable?' if adding_period else '/applications?') + urlencode({'term': term_id}))
    section_id = resolve_choice(exact, partial, selected_section)
    if section_id is None:
        if not candidates:
            return clarification(db, ('你的正式課表中沒有符合的班別，請確認課名或課號。' if adding_period else
                                      '你的初選登記中沒有符合的班別，請確認課名或課號。'), request_id, term,
                                 sources=[timetable])
        verb = '退選' if adding_period else '取消登記'
        return clarification(db, (f'找到多個符合的班別，請選擇要{verb}的一班。' if len(candidates) > 1 else
                                  f'請確認要{verb}的班別。'), request_id, term, candidates,
                             choice_action='drop' if adding_period else 'cancel', sources=[timetable])
    try:
        if adding_period:
            outcome = reg.drop_enrollment(db, term, st, section_id, user['id'], channel=channel)
            enrollment_id, total, section = outcome.enrollment.id, outcome.total_credits, outcome.section
            application_id = None
        else:
            application_id = reg.cancel_application(db, st.student_id, term_id, section_id, user['id'], channel=channel)
            enrollment_id, total = None, reg.enrolled_credits(db, st.student_id, term_id)
            section = reg.section_dict(db, reg.get_section(db, term_id, section_id))
    except DomainError as error:
        details = {**(error.details or {}), 'section_id': section_id,
                   'sources': [source(term_id, section_id, '查看班別'), timetable]}
        raise DomainError(error.status, error.code, error.message, details) from None
    submitted_at = reg.now(db)
    description = f'{section["school_name"]} {section["department_name"]} 的 {section["title"]} {section["section_no"]} 班'
    answer = (f'已退選 {description}，名額已釋出。本學期正式選課合計 {total} 學分。' if adding_period else
              f'已取消 {description} 的初選登記。初選截止前可以重新登記。')
    verb = '退選' if adding_period else '取消登記'
    return jsonable_encoder({
        'mode': 'drop_course', 'language': 'zh', 'answer': answer, 'as_of': submitted_at, 'request_id': request_id,
        'sources': [source(term_id, section_id, section['title']), timetable],
        'action': {
            'status': 'DROPPED' if adding_period else 'CANCELLED', 'term_id': term_id,
            'enrollment_id': enrollment_id, 'application_id': application_id, 'section_id': section_id,
            'school_code': section['school_code'], 'school_name': section['school_name'],
            'department_name': section['department_name'], 'course_title': section['title'],
            'section_no': section['section_no'], 'total_credits': str(total), 'remaining': section['remaining'],
            'submitted_at': submitted_at, 'course_code': section['code'], 'notification_id': None,
        },
        **({'transcript': f'我要{verb} {description}', 'transcript_status': 'CLEAR'} if channel == 'CHAT_VOICE' else {}),
    })
