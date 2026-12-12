"""v3.3.1: review of v3.3.0 against the teacher's Database.pdf: add/drop in the default deployment, rosters
for every selectable section, and the conflict / 18-credit rules at initial registration."""
# 【測試內容】v3.3.1 依老師 Database.pdf 審查後的修正：預設部署即可加退選、教師帳號、初選登記檢查。

from uuid import uuid4

from sqlalchemy import select

from app.cli import manage
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.models import (Application, AuditEvent, Enrollment, Instructor, NotificationOutbox, Section, Term,
                             User)
from app.cli.seed import seed, uid
from app.services import registration as reg
from conftest import signin

MAIN = uid('term/main')
INITIAL = uid('term/initial')


def section(code, number='A', slug='initial'):
    return uid(f'section/{slug}/{code}/{number}')


def apply(client, code, term=INITIAL):
    return client.put(f'/api/v1/me/terms/{term}/applications/{section(code)}')


def test_initial_registration_refuses_conflicts_and_more_than_18_credits(client):
    signin(client)  # student01 passed CS101 and CS201
    assert apply(client, 'CS302').status_code == 200            # Mon 09:30-12:30
    assert apply(client, 'CS302').status_code == 200            # re-submitting stays idempotent
    conflict = apply(client, 'CS101')                            # Mon/Wed 09:00-10:30
    assert conflict.status_code == 409 and conflict.json()['code'] == 'TIME_CONFLICT'
    assert conflict.json()['details']['conflicting_section_ids'] == [section('CS302')]
    assert '已登記班別' in conflict.json()['message']
    missing = apply(client, 'EE201')                             # needs EE101
    assert missing.status_code == 409 and missing.json()['code'] == 'PREREQUISITE_MISSING'
    for code in ('EE101', 'CS301', 'EE301', 'CS303', 'EE302'):  # 6 x 3 = 18 credits, back-to-back allowed
        assert apply(client, code).status_code == 200, code
    over = apply(client, 'CS304')
    assert over.status_code == 409 and over.json()['code'] == 'CREDIT_LIMIT_EXCEEDED'
    assert over.json()['details'] == {'total_credits': '21.0', 'credit_limit': '18.0'}
    with SessionLocal() as db:
        pending = db.scalars(select(Application).where(Application.student_id == uid('student/student01'),
                                                       Application.term_id == INITIAL,
                                                       Application.status == 'PENDING')).all()
        assert len(pending) == 6

    # The assistants use the same service: English (LangGraph) and the Chinese command.
    signin(client, 'student02')
    assert apply(client, 'CS302').status_code == 200
    english = client.post('/api/v1/chat', json={'message': 'Please add CS101 section A.', 'term_id': INITIAL},
                          headers={'Idempotency-Key': str(uuid4())})
    assert english.status_code == 409 and english.json()['code'] == 'TIME_CONFLICT'
    assert 'pending registration' in english.json()['message']
    chinese = client.post('/api/v1/chat', json={'message': '我要登記初選 CS101 A班', 'term_id': INITIAL},
                          headers={'Idempotency-Key': str(uuid4())})
    assert chinese.status_code == 409 and chinese.json()['code'] == 'TIME_CONFLICT'


def test_open_add_drop_moves_an_initial_term_to_formal_add_drop(client, monkeypatch, capsys):
    monkeypatch.setattr(settings, 'public_initial_term_id', INITIAL)
    signin(client, 'student02')
    assert apply(client, 'CS303').status_code == 200
    with SessionLocal() as db:
        assert reg.phase(db, db.get(Term, INITIAL)) == 'INITIAL'
    manage.open_add_drop(14)
    report = capsys.readouterr().out
    assert '"phase": "ADD_DROP"' in report and '錄取 1 筆' in report
    with SessionLocal() as db:
        assert reg.phase(db, db.get(Term, INITIAL)) == 'ADD_DROP'
        admitted = db.scalar(select(Enrollment).where(Enrollment.student_id == uid('student/student02'),
                                                      Enrollment.term_id == INITIAL))
        assert admitted.status == 'ENROLLED' and admitted.section_id == section('CS303')
        assert db.scalar(select(NotificationOutbox).where(NotificationOutbox.term_id == INITIAL,
                                                          NotificationOutbox.type == 'REGISTRATION_CONFIRMATION'))
        actions = set(db.scalars(select(AuditEvent.action).where(AuditEvent.term_id == INITIAL)))
        assert {'INITIAL_PERIOD_CONFIGURED', 'ALLOCATION_PUBLISHED', 'ADD_DROP_PERIOD_CONFIGURED'} <= actions
    # Formal add/drop now works on the web, and the command can be repeated safely.
    signin(client)
    add = client.post(f'/api/v1/me/terms/{INITIAL}/enrollments', json={'section_id': section('EE101')},
                      headers={'Idempotency-Key': str(uuid4())})
    assert add.status_code == 201, add.text
    manage.open_add_drop(14)
    with SessionLocal() as db:
        assert len(db.scalars(select(AuditEvent).where(AuditEvent.term_id == INITIAL,
                                                       AuditEvent.action == 'ALLOCATION_PUBLISHED')).all()) == 1
        assert reg.phase(db, db.get(Term, INITIAL)) == 'ADD_DROP'


def test_every_selectable_section_has_an_instructor_who_can_sign_in(client):
    seed('add-drop', recommendation_demo=True, university_demo=True, teacher_demo=True)
    with SessionLocal() as db:
        rows = db.execute(select(Section.id, Instructor.user_id, User.role, User.login, Instructor.name)
                          .join(Instructor, Instructor.id == Section.instructor_id)
                          .outerjoin(User, User.id == Instructor.user_id)
                          .where(Section.term_id == MAIN, Section.is_selectable)).all()
        assert len(rows) > 50
        assert [row.id for row in rows if row.user_id is None or row.role != 'INSTRUCTOR'] == []
        # Every section, the three-university catalog included, is taught by teacher01-teacher04.
        teachers = {'teacher01', 'teacher02', 'teacher03', 'teacher04'}
        assert {row.login for row in rows} == teachers and all(row.name == row.login for row in rows)
        assert db.scalar(select(User.id).where(User.login.like('teacher-%'))) is None
        catalog = db.scalar(select(Section).where(Section.term_id == MAIN, Section.id == uid('section/main/NTUST-ET-001/A')))
        assert catalog is not None
    signin(client)
    add = client.post(f'/api/v1/me/terms/{MAIN}/enrollments', json={'section_id': catalog.id},
                      headers={'Idempotency-Key': str(uuid4())})
    assert add.status_code == 201, add.text
    signin(client, 'teacher04')  # NTUST-ET catalog sections are taught by teacher04
    sections = client.get(f'/api/v1/instructor/terms/{MAIN}/sections').json()['items']
    assert catalog.id in {item['section_id'] for item in sections}
    roster = client.get(f'/api/v1/instructor/terms/{MAIN}/sections/{catalog.id}/roster').json()
    [row] = [item for item in roster['items'] if item['student_no'] == 'B11500001']
    grade = client.put(f'/api/v1/instructor/terms/{MAIN}/sections/{catalog.id}/roster/{row["enrollment_id"]}/grade',
                       json={'score': '88'})
    assert grade.status_code == 200 and grade.json()['score'] == '88.00'
    # Another teacher can read this class roster, but cannot grade it.
    signin(client, 'teacher03')
    other = client.get(f'/api/v1/instructor/terms/{MAIN}/sections/{catalog.id}/roster').json()
    assert other['can_grade'] is False and any(item['student_no'] == 'B11500001' for item in other['items'])
    assert client.put(f'/api/v1/instructor/terms/{MAIN}/sections/{catalog.id}/roster/{row["enrollment_id"]}/grade',
                      json={'score': '10'}).status_code == 403


def test_eligibility_during_initial_registration_uses_the_initial_rules(client):
    signin(client)
    url = f'/api/v1/me/terms/{INITIAL}/sections/{{}}/eligibility'
    open_seat = client.get(url.format(section('CS302'))).json()
    assert open_seat['phase'] == 'INITIAL' and open_seat['eligible'] is True and '初選登記' in open_seat['message']
    assert apply(client, 'CS302').status_code == 200
    assert client.get(url.format(section('CS302'))).json()['eligible'] is True  # its own pending registration
    conflict = client.get(url.format(section('CS101'))).json()
    assert (conflict['eligible'], conflict['reason_code']) == (False, 'TIME_CONFLICT')
    assert conflict['details']['conflicting_section_ids'] == [section('CS302')]
    english = client.post('/api/v1/chat', json={'message': 'Can I take CS303 section A?', 'term_id': INITIAL})
    assert english.status_code == 200 and 'initial registration' in english.json()['answer']
    english = client.post('/api/v1/chat', json={'message': 'Can I take CS101 section A?', 'term_id': INITIAL})
    assert 'overlaps' in english.json()['answer']
    chinese = client.post('/api/v1/chat', json={'message': '我可以加選電子學嗎', 'term_id': INITIAL}).json()
    # Chinese replies name the phase in Chinese instead of showing the INITIAL code.
    assert '先修' in chinese['answer'] and '初選' in chinese['answer'] and 'INITIAL' not in chinese['answer']


def test_unknown_account_login_also_verifies_a_password_hash(client, monkeypatch):
    """Review (v3.6.0): an unknown login returned without hashing, so timing revealed which accounts exist."""
    from app.core import auth
    calls = []
    original = auth.hasher

    class CountingHasher:
        def verify(self, stored, password):
            calls.append(stored)
            return original.verify(stored, password)

        def hash(self, password):
            return original.hash(password)

    monkeypatch.setattr(auth, 'hasher', CountingHasher())
    for name in ('nobody-here', 'student01'):
        response = client.post('/api/v1/auth/login', json={'login': name, 'password': 'wrong-password'})
        assert response.status_code == 401 and response.json()['code'] == 'INVALID_CREDENTIALS'
    assert len(calls) == 2
    assert client.post('/api/v1/auth/login', json={'login': 'student01', 'password': 'Demo123!'}).status_code == 200
