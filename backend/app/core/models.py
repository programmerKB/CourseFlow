"""PostgreSQL schema: relational constraints remain active for every writer."""
# 【檔案用途】資料表定義（SQLAlchemy ORM），對應 PostgreSQL 的資料表與約束。
# 【對應老師需求】T-05 每學期 18 學分（student_terms 的 CHECK 約束）、T-07 成績（grades）、T-08 PostgreSQL。
#   資料表本身由 alembic/ 的 migration 建立；這裡的約束讓「任何寫入者」都無法寫入不合法的資料。

from uuid import uuid4
from sqlalchemy import (Column, String, Text, Integer, BigInteger, Boolean, Numeric, Date, DateTime, Time,
                        ForeignKey, ForeignKeyConstraint, UniqueConstraint, CheckConstraint, Index, func, text)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from .catalog_data import NTUST_ID
from .db import Base


# 主鍵欄位：UUID，自動產生。
def ident():
    return Column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))


# 外鍵欄位：指向另一張表的 id，刪除時禁止（RESTRICT）。
def ref(table, **kw):
    return Column(UUID(as_uuid=False), ForeignKey(table + '.id', ondelete='RESTRICT'), nullable=False, **kw)


# 時間欄位：預設為寫入當下的時間。
def stamp(**kw):
    return Column(DateTime(timezone=True), nullable=False, server_default=func.now(), **kw)


# 使用者帳號（學生、教師、管理員共用）：登入名稱、密碼雜湊、角色、Email。
class User(Base):
    __tablename__ = 'users'
    id = ident()
    login = Column(String(255), unique=True, nullable=False)
    email = Column(String(320), nullable=False)
    password_hash = Column(Text, nullable=False)
    role = Column(String(16), nullable=False)
    is_active = Column(Boolean, nullable=False, server_default=text('true'))
    display_name = Column(String(255), nullable=False)
    __table_args__ = (CheckConstraint("login = lower(btrim(login)) AND login <> ''", name='ck_login_normalized'),
                      CheckConstraint("role IN ('STUDENT','INSTRUCTOR','ADMIN')", name='ck_user_role'))


# 登入 Session：只存 token 的雜湊，可撤銷、有到期時間。
class AuthSession(Base):
    __tablename__ = 'auth_sessions'
    token_hash = Column(String(64), primary_key=True)
    user_id = ref('users', index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True))


# 學校（臺大、臺師大、臺科大）。
class School(Base):
    __tablename__ = 'schools'
    id = ident()
    code = Column(String(16), unique=True, nullable=False)
    name = Column(String(255), nullable=False)


# 系所。
class Department(Base):
    __tablename__ = 'departments'
    id = ident()
    code = Column(String(64), nullable=False)
    name = Column(String(255), nullable=False)
    school_id = ref('schools', server_default=text(f"'{NTUST_ID}'::uuid"))
    __table_args__ = (UniqueConstraint('school_id', 'code', name='uq_department_school_code'),)


# 學生資料（學號、所屬系所），連到一個 User 帳號。
class Student(Base):
    __tablename__ = 'students'
    id = ident()
    user_id = ref('users', unique=True)
    student_no = Column(String(64), unique=True, nullable=False)
    department_id = ref('departments')
    name = Column(String(255), nullable=False)


# 授課教師資料，連到一個 INSTRUCTOR 帳號。
class Instructor(Base):
    __tablename__ = 'instructors'
    id = ident()
    name = Column(String(255), nullable=False)
    department_id = ref('departments')
    # Optional sign-in account; demo instructors without one can still teach sections.
    user_id = Column(UUID(as_uuid=False), ForeignKey('users.id', ondelete='RESTRICT', name='fk_instructor_user'),
                     unique=True)


# 學期（例如 115-1）：起訖日、是否公開、分發用的隨機種子。
class Term(Base):
    __tablename__ = 'terms'
    id = ident()
    code = Column(String(64), unique=True, nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    catalog_published_at = Column(DateTime(timezone=True))
    archived_at = Column(DateTime(timezone=True))
    allocation_seed = Column(Text, nullable=False)
    # 初選登記人數上限倍數：每班最多 floor(名額 × 倍數) 筆待分發登記；NULL 不限制（migration 0011）。
    initial_application_ratio = Column(Numeric(3, 1))
    __table_args__ = (CheckConstraint('start_date <= end_date', name='ck_term_dates'),
                      CheckConstraint('initial_application_ratio IS NULL OR initial_application_ratio BETWEEN 1.0 AND 10.0',
                                      name='ck_term_initial_application_ratio'))


# 選課時段：每學期一個 INITIAL（初選）與一個 ADD_DROP（加退選）。
class RegistrationPeriod(Base):
    __tablename__ = 'registration_periods'
    term_id = ref('terms', primary_key=True)
    kind = Column(String(16), primary_key=True)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=False)
    __table_args__ = (CheckConstraint("kind IN ('INITIAL','ADD_DROP')", name='ck_period_kind'),
                      CheckConstraint('starts_at < ends_at', name='ck_period_order'))


# 學生在某學期的設定：個人學分上限（資料庫約束最多 18，老師需求 T-05）。
class StudentTerm(Base):
    __tablename__ = 'student_terms'
    student_id = ref('students', primary_key=True)
    term_id = ref('terms', primary_key=True)
    credit_limit = Column(Numeric(4, 1), nullable=False)
    __table_args__ = (CheckConstraint('credit_limit BETWEEN 0 AND 18', name='ck_credit_limit'),)


# 課程（課號、課名、學分）。
class Course(Base):
    __tablename__ = 'courses'
    id = ident()
    code = Column(String(64), unique=True, nullable=False)
    department_id = ref('departments')
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False, server_default='')
    catalog_origin = Column(String(24), nullable=False, server_default='PROJECT_DEMO')
    source_url = Column(Text)
    __table_args__ = (CheckConstraint("""
        (catalog_origin = 'PROJECT_DEMO' AND source_url IS NULL)
        OR (catalog_origin = 'UNIVERSITY_REFERENCE' AND source_url IS NOT NULL
            AND source_url LIKE 'https://%' AND length(source_url) > 8)
    """, name='ck_course_catalog_source'),)


# 課程別名（英文名、簡稱），讓助理聽得懂不同說法。
class CourseAlias(Base):
    __tablename__ = 'course_aliases'
    course_id = ref('courses', primary_key=True)
    normalized_alias = Column(String(255), primary_key=True)
    __table_args__ = (CheckConstraint("normalized_alias <> ''", name='ck_course_alias_not_empty'),
                      Index('ix_course_alias_lookup', 'normalized_alias', 'course_id'))


# 課程主題（例如大型語言模型），用於推薦。
class Topic(Base):
    __tablename__ = 'topics'
    id = ident()
    code = Column(String(64), nullable=False, unique=True)
    label = Column(String(100), nullable=False)


# 課程與主題的對應。
class CourseTopic(Base):
    __tablename__ = 'course_topics'
    course_id = ref('courses', primary_key=True)
    topic_id = ref('topics', primary_key=True)
    __table_args__ = (Index('ix_course_topics_topic_course', 'topic_id', 'course_id'),)


# 開課班別：哪門課、哪位老師、名額、是否開放選課。
class Section(Base):
    __tablename__ = 'sections'
    id = ident()
    term_id = ref('terms')
    course_id = ref('courses')
    section_no = Column(String(32), nullable=False)
    instructor_id = ref('instructors')
    credits = Column(Numeric(4, 1), nullable=False)
    capacity = Column(Integer, nullable=False)
    is_selectable = Column(Boolean, nullable=False, server_default=text('true'))
    __table_args__ = (UniqueConstraint('term_id', 'course_id', 'section_no', name='uq_section_number'),
                      UniqueConstraint('id', 'term_id', 'course_id', name='uq_section_identity'),
                      CheckConstraint('credits > 0', name='ck_section_credits'),
                      CheckConstraint('capacity >= 0', name='ck_section_capacity'), Index('ix_sections_term', 'term_id'),
                      Index('ix_sections_instructor_term', 'instructor_id', 'term_id'))


# 班別的上課時段（星期、開始、結束），用來檢查衝堂（老師需求 T-04）。
class SectionMeeting(Base):
    __tablename__ = 'section_meetings'
    id = ident()
    section_id = ref('sections')
    weekday = Column(Integer, nullable=False)
    start_time = Column(Time, nullable=False)
    end_time = Column(Time, nullable=False)
    room = Column(String(255), nullable=False, server_default='')
    __table_args__ = (UniqueConstraint('section_id', 'weekday', 'start_time', 'end_time', name='uq_meeting'),
                      CheckConstraint('weekday BETWEEN 1 AND 7', name='ck_meeting_day'),
                      CheckConstraint('start_time < end_time', name='ck_meeting_time'))


# 班別的先修課程。
class SectionPrerequisite(Base):
    __tablename__ = 'section_prerequisites'
    section_id = ref('sections', primary_key=True)
    required_course_id = ref('courses', primary_key=True)


# 學生已修過的課（判斷先修是否通過）。
class CourseCompletion(Base):
    __tablename__ = 'course_completions'
    student_id = ref('students', primary_key=True)
    course_id = ref('courses', primary_key=True)
    completed_term_id = ref('terms', primary_key=True)


# 一次初選分發的紀錄（種子、錄取 / 未錄取人數、公布時間）；每學期只會有一次。
class AllocationRun(Base):
    __tablename__ = 'allocation_runs'
    id = ident()
    term_id = ref('terms', unique=True)
    algorithm_version = Column(String(64), nullable=False)
    seed = Column(Text, nullable=False)
    published_at = stamp()
    accepted_count = Column(Integer, nullable=False, server_default='0')
    rejected_count = Column(Integer, nullable=False, server_default='0')
    __table_args__ = (UniqueConstraint('term_id', 'id', name='uq_run_term'),
                      CheckConstraint('accepted_count >= 0 AND rejected_count >= 0', name='ck_run_counts'))


# 學生 + 班別相關資料表共用的外鍵約束（確保學生、學期、班別互相一致）。
def student_section_constraints(name):
    return (ForeignKeyConstraint(['student_id', 'term_id'], ['student_terms.student_id', 'student_terms.term_id'], ondelete='RESTRICT', name=f'fk_{name}_student_term'),
            ForeignKeyConstraint(['section_id', 'term_id', 'course_id'], ['sections.id', 'sections.term_id', 'sections.course_id'], ondelete='RESTRICT', name=f'fk_{name}_section'),
            UniqueConstraint('student_id', 'term_id', 'section_id', name=f'uq_{name}_section'))


# 初選登記（待分發 PENDING → 錄取 ACCEPTED / 未錄取 REJECTED / 取消 CANCELLED）。
class Application(Base):
    __tablename__ = 'applications'
    id = ident()
    student_id = Column(UUID(as_uuid=False), nullable=False)
    term_id = Column(UUID(as_uuid=False), nullable=False)
    course_id = Column(UUID(as_uuid=False), nullable=False)
    section_id = Column(UUID(as_uuid=False), nullable=False)
    status = Column(String(16), nullable=False, server_default='PENDING')
    submitted_at = stamp()
    decided_at = Column(DateTime(timezone=True))
    reason_code = Column(String(64))
    allocation_run_id = Column(UUID(as_uuid=False))
    __table_args__ = (*student_section_constraints('application'),
                      ForeignKeyConstraint(['term_id', 'allocation_run_id'], ['allocation_runs.term_id', 'allocation_runs.id'], ondelete='RESTRICT', name='fk_application_run'),
                      CheckConstraint("status IN ('PENDING','CANCELLED','ACCEPTED','REJECTED')", name='ck_application_status'),
                      Index('uq_pending_course', 'student_id', 'term_id', 'course_id', unique=True, postgresql_where=text("status = 'PENDING'")),
                      Index('ix_pending_term', 'term_id', postgresql_where=text("status = 'PENDING'")))


# 正式選課紀錄（ENROLLED 已選上 / DROPPED 已退選）；同一學生同一學期同一門課只能有一筆有效紀錄。
class Enrollment(Base):
    __tablename__ = 'enrollments'
    id = ident()
    student_id = Column(UUID(as_uuid=False), nullable=False)
    term_id = Column(UUID(as_uuid=False), nullable=False)
    course_id = Column(UUID(as_uuid=False), nullable=False)
    section_id = Column(UUID(as_uuid=False), nullable=False)
    status = Column(String(16), nullable=False)
    source = Column(String(16), nullable=False)
    updated_at = stamp()
    __table_args__ = (*student_section_constraints('enrollment'),
                      CheckConstraint("status IN ('ENROLLED','DROPPED')", name='ck_enrollment_status'),
                      CheckConstraint("source IN ('INITIAL','ADD_DROP')", name='ck_enrollment_source'),
                      Index('uq_enrolled_course', 'student_id', 'term_id', 'course_id', unique=True, postgresql_where=text("status = 'ENROLLED'")),
                      Index('ix_enrolled_section', 'section_id', postgresql_where=text("status = 'ENROLLED'")))


# 助理產生的「試排草案」：只屬於學生本人，確認後才正式送出。
class SelectionPlan(Base):
    __tablename__ = 'selection_plans'
    id = ident()
    student_id = Column(UUID(as_uuid=False), nullable=False)
    term_id = Column(UUID(as_uuid=False), nullable=False)
    phase = Column(String(16), nullable=False)
    status = Column(String(16), nullable=False, server_default='DRAFT')
    created_at = stamp()
    expires_at = Column(DateTime(timezone=True), nullable=False)
    confirmed_at = Column(DateTime(timezone=True))
    __table_args__ = (
        ForeignKeyConstraint(['student_id', 'term_id'], ['student_terms.student_id', 'student_terms.term_id'],
                             ondelete='RESTRICT', name='fk_plan_student_term'),
        UniqueConstraint('id', 'term_id', name='uq_plan_term'),
        CheckConstraint("phase IN ('INITIAL','ADD_DROP')", name='ck_plan_phase'),
        CheckConstraint("status IN ('DRAFT','SUBMITTED')", name='ck_plan_status'),
        CheckConstraint('created_at < expires_at', name='ck_plan_expiry'),
        CheckConstraint("(status = 'SUBMITTED') = (confirmed_at IS NOT NULL)", name='ck_plan_confirmation'),
        Index('ix_plan_student_term', 'student_id', 'term_id'),
    )


# 試排草案中的一個班別。
class SelectionPlanItem(Base):
    __tablename__ = 'selection_plan_items'
    plan_id = Column(UUID(as_uuid=False), primary_key=True)
    section_id = Column(UUID(as_uuid=False), primary_key=True)
    term_id = Column(UUID(as_uuid=False), nullable=False)
    course_id = Column(UUID(as_uuid=False), nullable=False)
    position = Column(Integer, nullable=False)
    __table_args__ = (
        ForeignKeyConstraint(['plan_id', 'term_id'], ['selection_plans.id', 'selection_plans.term_id'],
                             ondelete='RESTRICT', name='fk_plan_item_plan'),
        ForeignKeyConstraint(['section_id', 'term_id', 'course_id'], ['sections.id', 'sections.term_id', 'sections.course_id'],
                             ondelete='RESTRICT', name='fk_plan_item_section'),
        UniqueConstraint('plan_id', 'position', name='uq_plan_item_position'),
        UniqueConstraint('plan_id', 'course_id', name='uq_plan_item_course'),
        CheckConstraint('position BETWEEN 1 AND 5', name='ck_plan_item_position'),
    )


# 稽核紀錄：誰在什麼時候做了什麼（加退選、改成績、分發…）。
class AuditEvent(Base):
    __tablename__ = 'audit_events'
    id = ident()
    actor_user_id = Column(UUID(as_uuid=False), ForeignKey('users.id', ondelete='RESTRICT'))
    term_id = ref('terms')
    action = Column(String(128), nullable=False)
    target_type = Column(String(64), nullable=False)
    target_id = Column(UUID(as_uuid=False))
    occurred_at = stamp()
    payload = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))


# 重送保護：保存 Idempotency-Key 對應的第一次回應，同一請求重送時直接回傳，不會重複選課。
class IdempotencyKey(Base):
    __tablename__ = 'idempotency_keys'
    student_id = Column(UUID(as_uuid=False), primary_key=True)
    term_id = Column(UUID(as_uuid=False), primary_key=True)
    request_key = Column(String(200), primary_key=True)
    request_fingerprint = Column(String(64), nullable=False)
    response_status = Column(Integer, nullable=False)
    response_body = Column(JSONB, nullable=False)
    created_at = stamp()
    __table_args__ = (ForeignKeyConstraint(['student_id', 'term_id'], ['student_terms.student_id', 'student_terms.term_id'], ondelete='RESTRICT'),
                      CheckConstraint('response_status IN (200,201,204)', name='ck_idempotency_success'))


# 待寄信件（Outbox）：選課交易寫入，worker.py 取出寄送；記錄狀態、重試次數、Gmail 訊息 ID。
class NotificationOutbox(Base):
    __tablename__ = 'notification_outbox'
    id = ident()
    event_key = Column(String(255), nullable=False, unique=True)
    # 不屬於任何學期的通知（登入通知 LOGIN_ALERT）為 NULL。
    term_id = Column(UUID(as_uuid=False), ForeignKey('terms.id', ondelete='RESTRICT'))
    recipient_user_id = ref('users')
    type = Column(String(64), nullable=False)
    payload = Column(JSONB, nullable=False, default=dict)
    status = Column(String(16), nullable=False, server_default='PENDING')
    attempt_count = Column(Integer, nullable=False, server_default='0')
    next_attempt_at = stamp()
    lease_until = Column(DateTime(timezone=True))
    claim_token = Column(UUID(as_uuid=False))
    sent_at = Column(DateTime(timezone=True))
    last_error = Column(Text)
    provider_message_id = Column(String(255))
    __table_args__ = (CheckConstraint("status IN ('PENDING','PROCESSING','SENT','FAILED')", name='ck_outbox_status'),
                      CheckConstraint('attempt_count BETWEEN 0 AND 3', name='ck_outbox_attempts'),
                      Index('ix_outbox_poll', 'status', 'next_attempt_at'),
                      # 登入通知的重複與每小時上限檢查（services/login_alert.py）。
                      Index('ix_outbox_login_alert_recipient', 'recipient_user_id',
                            postgresql_where=text("type = 'LOGIN_ALERT'")))


# 成績：每筆選課目前的分數（0–100）；修改歷程記在 audit_events（老師需求 T-07）。
class Grade(Base):
    """Current score for one enrollment; the change history lives in audit_events."""
    __tablename__ = 'grades'
    enrollment_id = Column(UUID(as_uuid=False), ForeignKey('enrollments.id', ondelete='RESTRICT'), primary_key=True)
    score = Column(Numeric(5, 2), nullable=False)
    graded_by_user_id = ref('users')
    created_at = stamp()
    updated_at = stamp()
    __table_args__ = (CheckConstraint('score BETWEEN 0 AND 100', name='ck_grade_score'),
                      CheckConstraint('created_at <= updated_at', name='ck_grade_times'))


# 初選登記、還在等待分發的學生的成績。分發錄取時在同一交易轉成正式選課的成績（grades）；
# 未錄取或取消登記時不顯示，同一位學生再登記同一班時會再出現。
class ApplicationGrade(Base):
    """Score given while an initial registration awaits allocation; moved to grades on acceptance."""
    __tablename__ = 'application_grades'
    application_id = Column(UUID(as_uuid=False), ForeignKey('applications.id', ondelete='RESTRICT'), primary_key=True)
    score = Column(Numeric(5, 2), nullable=False)
    graded_by_user_id = ref('users')
    created_at = stamp()
    updated_at = stamp()
    __table_args__ = (CheckConstraint('score BETWEEN 0 AND 100', name='ck_application_grade_score'),
                      CheckConstraint('created_at <= updated_at', name='ck_application_grade_times'))


# 每次 Agent 呼叫 Llama 的效能紀錄：耗時、token 數、tokens/s、RAM / VRAM（不記錄訊息內容）。
class LlmInferenceMetric(Base):
    """One agent call to the local Llama model: timings, tokens and memory, never the message."""
    __tablename__ = 'llm_inference_metrics'
    id = ident()
    occurred_at = stamp()
    purpose = Column(String(32), nullable=False)
    model = Column(String(255), nullable=False)
    api_style = Column(String(16), nullable=False)
    status = Column(String(64), nullable=False)
    client_ms = Column(Integer)
    total_ms = Column(Integer)
    load_ms = Column(Integer)
    prompt_eval_ms = Column(Integer)
    eval_ms = Column(Integer)
    prompt_tokens = Column(Integer)
    cached_prompt_tokens = Column(Integer)
    output_tokens = Column(Integer)
    prompt_tps = Column(Numeric(10, 1))
    output_tps = Column(Numeric(10, 1))
    model_bytes = Column(BigInteger)
    vram_bytes = Column(BigInteger)
    context_length = Column(Integer)
    api_rss_bytes = Column(BigInteger)
    __table_args__ = (Index('ix_llm_metrics_occurred', 'occurred_at'),)
