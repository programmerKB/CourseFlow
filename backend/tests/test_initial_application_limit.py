# 【測試內容】初選登記人數上限：每班最多 floor(名額 × 學期倍數) 筆待分發登記，管理員可設定或取消；
#   重送自己的登記不受影響、取消後釋出、併發時不超收，migration 0011 可升降級。

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.db import SessionLocal, engine
from app.core.models import Application, AuditEvent, Section
from app.main import app
from app.services.admission import AdmissionState, evaluate_admission
from app.cli.seed import uid
from conftest import signin

INITIAL = uid('term/initial')
CS101 = uid('section/initial/CS101/A')
LIMIT_PATH = f'/api/v1/admin/terms/{INITIAL}/initial-application-limit'


def apply(c, section=CS101):
    return c.put(f'/api/v1/me/terms/{INITIAL}/applications/{section}')


def set_capacity(section, capacity):
    with SessionLocal.begin() as db:
        db.get(Section, section).capacity = capacity


def set_ratio(c, ratio):
    signin(c, 'admin')
    return c.put(LIMIT_PATH, json={'initial_application_ratio': ratio})


def pending(section=CS101):
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(Application).where(
            Application.section_id == section, Application.status == 'PENDING'))


def test_initial_registration_stops_at_capacity_times_ratio(client):
    set_capacity(CS101, 2)
    section = client.get(f'/api/v1/terms/{INITIAL}/sections/{CS101}').json()
    # Without a ratio the term keeps the earlier behaviour: no limit.
    assert section['application_limit'] is None and section['application_count'] == 0
    assert [t['initial_application_ratio'] for t in client.get('/api/v1/terms').json() if t['id'] == INITIAL] == [None]

    signin(client)
    assert client.put(LIMIT_PATH, json={'initial_application_ratio': 1.5}).status_code == 403
    saved = set_ratio(client, 1.5)
    assert saved.status_code == 200, saved.text
    assert Decimal(str(saved.json()['initial_application_ratio'])) == Decimal('1.5')
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(
            AuditEvent.action == 'INITIAL_LIMIT_UPDATED', AuditEvent.term_id == INITIAL)) == 1
    section = client.get(f'/api/v1/admin/terms/{INITIAL}/sections/{CS101}').json()
    assert section['application_limit'] == 3  # floor(2 x 1.5)

    for name in ('student01', 'student02', 'student03'):
        assert apply(signin(client, name)).status_code == 200
    refused = apply(signin(client, 'student04'))
    assert refused.status_code == 409
    assert refused.json()['code'] == 'APPLICATION_LIMIT_REACHED'
    assert '初選登記人數已達上限' in refused.json()['message']
    assert refused.json()['details'] == {'application_count': 3, 'application_limit': 3}
    check = client.get(f'/api/v1/me/terms/{INITIAL}/sections/{CS101}/eligibility').json()
    assert check['eligible'] is False and check['reason_code'] == 'APPLICATION_LIMIT_REACHED'
    public = client.get(f'/api/v1/terms/{INITIAL}/sections/{CS101}').json()
    assert (public['application_count'], public['application_limit']) == (3, 3)

    # A student who already registered can resend and still passes the eligibility check.
    first = signin(client, 'student01')
    assert apply(first).status_code == 200
    assert client.get(f'/api/v1/me/terms/{INITIAL}/sections/{CS101}/eligibility').json()['eligible'] is True
    assert pending() == 3

    # Cancelling frees one place.
    assert client.delete(f'/api/v1/me/terms/{INITIAL}/applications/{CS101}').status_code == 204
    assert apply(signin(client, 'student04')).status_code == 200

    # Lowering the ratio keeps existing registrations but stops new ones; clearing it removes the limit.
    assert set_ratio(client, 1.0).status_code == 200
    assert pending() == 3
    assert apply(signin(client, 'student05')).json()['code'] == 'APPLICATION_LIMIT_REACHED'
    assert set_ratio(client, None).json()['initial_application_ratio'] is None
    assert client.get(f'/api/v1/admin/terms/{INITIAL}/sections/{CS101}').json()['application_limit'] is None
    assert apply(signin(client, 'student05')).status_code == 200
    assert pending() == 4


def test_initial_limit_input_is_validated(client):
    signin(client, 'admin')
    for body in ({'initial_application_ratio': 0.5}, {'initial_application_ratio': 1.25},
                 {'initial_application_ratio': 11}, {}, {'initial_application_ratio': 2, 'extra': 1}):
        assert client.put(LIMIT_PATH, json=body).status_code == 422, body
    missing = client.put(f'/api/v1/admin/terms/{uid("term/none")}/initial-application-limit',
                         json={'initial_application_ratio': 2})
    assert missing.status_code == 404
    # The ratio can still be changed after the catalog is published (the initial term is published).
    assert client.put(LIMIT_PATH, json={'initial_application_ratio': 10}).status_code == 200


def test_concurrent_registrations_never_pass_the_limit():
    set_capacity(CS101, 1)
    admin = TestClient(app)
    try:
        assert set_ratio(admin, 2).status_code == 200
    finally:
        admin.close()
    clients = [signin(TestClient(app), f'student{n:02}') for n in range(1, 11)]
    try:
        with ThreadPoolExecutor(max_workers=10) as pool:
            responses = list(pool.map(apply, clients))
        assert sum(r.status_code == 200 for r in responses) == 2
        assert sorted(r.json()['code'] for r in responses if r.status_code != 200) == ['APPLICATION_LIMIT_REACHED'] * 8
        assert pending() == 2
    finally:
        for c in clients:
            c.close()


def test_rule_counts_other_students_but_not_the_students_own_registration():
    section = {'id': 's1', 'term_id': 't', 'course_id': 'c1', 'is_selectable': True, 'prerequisites': [],
               'meetings': [], 'credits': Decimal('3.0'), 'remaining': 0,
               'application_count': 2, 'application_limit': 2}
    empty = AdmissionState([], [], set(), Decimal('18.0'))
    assert evaluate_admission('t', section, empty, 'INITIAL')[0] == 'APPLICATION_LIMIT_REACHED'
    # A trial-schedule confirmation revalidates with the same function and is refused too.
    assert evaluate_admission('t', section, empty, 'INITIAL', planned=[], keep_existing_pending=True)[0] \
        == 'APPLICATION_LIMIT_REACHED'
    own = AdmissionState([], [section], set(), Decimal('18.0'))
    assert evaluate_admission('t', section, own, 'INITIAL', keep_existing_pending=True) == (None, None)
    assert evaluate_admission('t', {**section, 'application_limit': None}, empty, 'INITIAL') == (None, None)
    # Add/drop keeps checking seats, not registrations.
    assert evaluate_admission('t', section, empty, 'ADD_DROP')[0] == 'SECTION_FULL'


def alembic(*args):
    subprocess.run([sys.executable, '-m', 'alembic', *args], cwd=Path(__file__).resolve().parents[1], check=True,
                   env=dict(os.environ), capture_output=True)


def test_migration_0011_adds_and_removes_the_ratio(client):
    assert set_ratio(client, 2.5).status_code == 200
    engine.dispose()
    try:
        alembic('downgrade', '0010')
        with engine.begin() as conn:
            assert conn.scalar(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'terms' "
                                    "AND column_name = 'initial_application_ratio'")) == 0
        alembic('upgrade', 'head')
        with engine.begin() as conn:
            assert conn.scalar(text('SELECT count(*) FROM terms WHERE initial_application_ratio IS NOT NULL')) == 0
            conn.execute(text('UPDATE terms SET initial_application_ratio = 10.0'))
            with pytest.raises(IntegrityError, match='ck_term_initial_application_ratio'), conn.begin_nested():
                conn.execute(text('UPDATE terms SET initial_application_ratio = 0.5'))
    finally:
        engine.dispose()
        alembic('upgrade', 'head')
