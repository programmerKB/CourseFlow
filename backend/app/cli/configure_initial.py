"""Apply the deployment's explicit 115-1 registration dates (INITIAL_* and ADD_DROP_*).

* INITIAL_START_AT / INITIAL_END_AT set the initial registration period. Once an allocation has
  been published the period is kept as it is and the values are skipped with a warning, so the
  published results stay consistent and the deployment still continues.
* ADD_DROP_START_AT / ADD_DROP_END_AT set the formal add/drop period; it may not start before
  initial registration ends.
* Without ADD_DROP_*, an add/drop period that would start before initial registration ends moves
  to start when it ends (keeping at least two weeks), so the term always reaches add/drop.
"""
# 【檔案用途】依 .env 的 INITIAL_* / ADD_DROP_* 設定，套用 115-1 的初選與加退選時段。
# 【執行方式】deploy.sh 在 API 啟動前執行 python -m app.cli.configure_initial

import argparse
import sys
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, text

from ..core.config import settings
from ..core.db import SessionLocal
from ..core.models import AllocationRun, RegistrationPeriod, Term
from ..services.registration import audit
from .seed import uid

TAIPEI = ZoneInfo('Asia/Taipei')
MIN_ADD_DROP = timedelta(days=14)


# 時間轉成臺北時間字串（輸出訊息用）。
def taipei(value):
    return f'{value.astimezone(TAIPEI):%Y/%m/%d %H:%M}'


# 比對並更新時段；回傳做了哪些變更（只檢查時不修改）。
def configure_initial_window(*, check_only=False, allow_missing=False, warn=None):
    """Return a list of the changes made (empty when nothing changed or when only checking)."""
    start, end = settings.initial_start_at, settings.initial_end_at
    add_start, add_end = settings.add_drop_start_at, settings.add_drop_end_at
    if start is None and add_start is None:
        return []
    warn = warn or (lambda message: print(message, file=sys.stderr))
    term_id = uid('term/main')
    with SessionLocal.begin() as db:
        # Checking may happen before the first migration. A fresh installation will seed the term.
        if check_only and db.scalar(text("SELECT to_regclass('registration_periods')")) is None:
            if allow_missing:
                return []
            raise ValueError('資料庫尚未初始化，請先部署 115-1。')
        term = db.scalar(select(Term.id).where(Term.id == term_id).with_for_update())
        initial = db.get(RegistrationPeriod, (term_id, 'INITIAL')) if term else None
        add_drop = db.get(RegistrationPeriod, (term_id, 'ADD_DROP')) if term else None
        if initial is None or add_drop is None:
            if check_only and allow_missing and term is None:
                return []
            raise ValueError('找不到 115-1 的初選或加退選時段。請先初始化此學期。')
        published = db.scalar(select(AllocationRun.id).where(AllocationRun.term_id == term_id)) is not None

        new_initial = (initial.starts_at, initial.ends_at)
        if start is not None and (start, end) != new_initial:
            if published:
                if not check_only:
                    warn(f'115-1 已公布分發結果，初選時段維持 {taipei(initial.starts_at)} 至 {taipei(initial.ends_at)}，'
                         '略過 .env 的 INITIAL_START_AT／INITIAL_END_AT。不再需要時請從 .env 移除這兩行。')
            else:
                new_initial = (start, end)
        initial_end = new_initial[1]
        new_add_drop, reason = (add_drop.starts_at, add_drop.ends_at), None
        if add_start is not None:
            if add_start < initial_end:
                raise ValueError(f'ADD_DROP_START_AT 不可早於初選截止時間 {taipei(initial_end)}（臺北時間）。')
            new_add_drop, reason = (add_start, add_end), 'configured'
        elif add_drop.starts_at < initial_end:
            duration = max(add_drop.ends_at - add_drop.starts_at, MIN_ADD_DROP)
            new_add_drop, reason = (initial_end, initial_end + duration), 'follows_initial'
        if check_only:
            return []

        changes = []
        if new_initial != (initial.starts_at, initial.ends_at):
            previous = {'starts_at': initial.starts_at, 'ends_at': initial.ends_at}
            initial.starts_at, initial.ends_at = new_initial
            audit(db, None, term_id, 'INITIAL_PERIOD_CONFIGURED', 'term', term_id,
                  {'previous': previous, 'starts_at': new_initial[0], 'ends_at': new_initial[1]})
            changes.append(f'115-1 初選時段已更新　{taipei(new_initial[0])} 至 {taipei(new_initial[1])}（臺北時間）')
        if new_add_drop != (add_drop.starts_at, add_drop.ends_at):
            previous = {'starts_at': add_drop.starts_at, 'ends_at': add_drop.ends_at}
            add_drop.starts_at, add_drop.ends_at = new_add_drop
            audit(db, None, term_id, 'ADD_DROP_PERIOD_CONFIGURED', 'term', term_id,
                  {'previous': previous, 'starts_at': new_add_drop[0], 'ends_at': new_add_drop[1], 'reason': reason})
            changes.append(f'115-1 加退選時段已更新　{taipei(new_add_drop[0])} 至 {taipei(new_add_drop[1])}（臺北時間）'
                           + ('，接在初選截止之後' if reason == 'follows_initial' else ''))
    return changes


# 命令列入口（--check 只檢查不修改）。
def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--allow-missing', action='store_true')
    args = parser.parse_args()
    try:
        changes = configure_initial_window(check_only=args.check, allow_missing=args.allow_missing)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    for change in changes:
        print(change)


if __name__ == '__main__':
    main()
