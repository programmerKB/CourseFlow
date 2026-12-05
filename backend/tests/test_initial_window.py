# 【測試內容】.env 的初選 / 加退選時段設定：格式檢查、套用後保留既有登記、分發後的處理。

from datetime import timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import Settings, settings
from app.cli.configure_initial import configure_initial_window
from app.core.db import SessionLocal
from app.core.models import AllocationRun, Application, AuditEvent, RegistrationPeriod
from app.cli.seed import uid
from conftest import FIXED, signin


MAIN = uid('term/main')


@pytest.mark.parametrize('dates', [
    {'initial_start_at': '2026-11-24T09:00:00+08:00', 'initial_end_at': ''},
    {'initial_start_at': '2026-11-24T09:00:00', 'initial_end_at': '2026-11-25T09:00:00+08:00'},
    {'initial_start_at': '2026-11-25T09:00:00+08:00', 'initial_end_at': '2026-11-24T09:00:00+08:00'},
])
def test_initial_window_rejects_missing_naive_or_reversed_dates(dates):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **dates)


def test_initial_window_update_keeps_applications_and_is_idempotent(client, monkeypatch):
    monkeypatch.setattr(settings, 'public_initial_term_id', MAIN)
    old_start, old_end = FIXED - timedelta(days=2), FIXED + timedelta(days=1)
    start, end = FIXED - timedelta(days=1), FIXED + timedelta(days=20)
    monkeypatch.setattr(settings, 'initial_start_at', start)
    monkeypatch.setattr(settings, 'initial_end_at', end)
    with SessionLocal.begin() as db:
        db.delete(db.scalar(select(AllocationRun).where(AllocationRun.term_id == MAIN)))
        period = db.get(RegistrationPeriod, (MAIN, 'INITIAL'))
        period.starts_at, period.ends_at = old_start, old_end

    signin(client)
    base = f'/api/v1/me/terms/{MAIN}'
    section = uid('section/main/CS101/A')
    response = client.put(f'{base}/applications/{section}')
    assert response.status_code == 200
    application_id = response.json()['application_id']
    assert not configure_initial_window(check_only=True)
    with SessionLocal() as db:
        assert db.get(RegistrationPeriod, (MAIN, 'INITIAL')).ends_at == old_end
    assert configure_initial_window()
    assert not configure_initial_window()
    with SessionLocal() as db:
        assert db.get(Application, application_id).status == 'PENDING'
        assert (db.get(RegistrationPeriod, (MAIN, 'INITIAL')).starts_at,
                db.get(RegistrationPeriod, (MAIN, 'INITIAL')).ends_at) == (start, end)
        assert len(list(db.scalars(select(AuditEvent).where(AuditEvent.action == 'INITIAL_PERIOD_CONFIGURED')))) == 1
    status = client.get(f'/api/v1/terms/{MAIN}/registration').json()
    assert status['phase'] == 'INITIAL' and [p['kind'] for p in status['periods']] == ['INITIAL', 'ADD_DROP']
    # Add/drop no longer overlaps: it starts when the configured initial registration ends.
    with SessionLocal() as db:
        add_drop = db.get(RegistrationPeriod, (MAIN, 'ADD_DROP'))
        assert add_drop.starts_at == end and add_drop.ends_at - add_drop.starts_at >= timedelta(days=14)
        assert len(list(db.scalars(select(AuditEvent).where(AuditEvent.action == 'ADD_DROP_PERIOD_CONFIGURED')))) == 1


def test_initial_window_after_allocation_is_skipped_and_add_drop_can_be_set(monkeypatch):
    monkeypatch.setattr(settings, 'initial_start_at', FIXED - timedelta(days=5))
    monkeypatch.setattr(settings, 'initial_end_at', FIXED + timedelta(days=2))
    with SessionLocal() as db:
        before = db.get(RegistrationPeriod, (MAIN, 'INITIAL'))
        before = (before.starts_at, before.ends_at)
    warnings = []
    # Published results keep their initial period; the deployment continues with a warning.
    assert configure_initial_window(check_only=True) == []
    assert configure_initial_window(warn=warnings.append) == []
    assert '已公布分發結果' in warnings[0] and 'INITIAL_START_AT' in warnings[0]
    with SessionLocal() as db:
        initial = db.get(RegistrationPeriod, (MAIN, 'INITIAL'))
        assert (initial.starts_at, initial.ends_at) == before
    # ADD_DROP_* may still be set after allocation, but never before initial registration ends.
    monkeypatch.setattr(settings, 'add_drop_start_at', before[1] - timedelta(hours=1))
    monkeypatch.setattr(settings, 'add_drop_end_at', FIXED + timedelta(days=40))
    with pytest.raises(ValueError, match='ADD_DROP_START_AT'):
        configure_initial_window(check_only=True)
    monkeypatch.setattr(settings, 'add_drop_start_at', FIXED + timedelta(days=1))
    changes = configure_initial_window(warn=warnings.append)
    assert len(changes) == 1 and '加退選時段已更新' in changes[0]
    with SessionLocal() as db:
        add_drop = db.get(RegistrationPeriod, (MAIN, 'ADD_DROP'))
        assert (add_drop.starts_at, add_drop.ends_at) == (FIXED + timedelta(days=1), FIXED + timedelta(days=40))
    assert configure_initial_window(warn=warnings.append) == []  # idempotent
    with SessionLocal.begin() as db:
        db.delete(db.scalar(select(AllocationRun).where(AllocationRun.term_id == MAIN)))
    # Before allocation the initial period is applied.
    monkeypatch.setattr(settings, 'add_drop_start_at', None)
    monkeypatch.setattr(settings, 'add_drop_end_at', None)
    assert '初選時段已更新' in configure_initial_window()[0]


@pytest.mark.parametrize('dates', [
    {'add_drop_start_at': '2026-12-01T09:00:00+08:00', 'add_drop_end_at': ''},
    {'add_drop_start_at': '2026-12-31T09:00:00+08:00', 'add_drop_end_at': '2026-12-01T09:00:00+08:00'},
])
def test_add_drop_window_settings_are_validated(dates):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **dates)
    # Settings never compare the two windows: a stale INITIAL_END_AT must not stop the API from
    # starting after an allocation; app.cli.configure_initial checks the period actually in effect.
    Settings(_env_file=None, initial_start_at='2026-11-24T09:00:00+08:00', initial_end_at='2026-12-31T09:00:00+08:00',
             add_drop_start_at='2026-12-06T09:00:00+08:00', add_drop_end_at='2027-01-06T09:00:00+08:00')
