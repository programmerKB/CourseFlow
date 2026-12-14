"""以當下課表與班別快照判斷選課資格，供初選、加選、分發及試排共用。"""
# 【檔案用途】選課資格規則（純計算，不查資料庫）：用「目前課表＋班別資料」判斷能不能選。
# 【對應老師需求】T-04 不得衝堂、T-05 每學期最多 18 學分（網頁、英文 Agent、中文助理共用同一份規則）
# 【呼叫者】services/registration.py（加選、初選登記、分發、試排確認）、agent/recommendation.py 與 agent/roadmap.py（推薦時預先檢查）；
#   其他程式透過 registration 取用（例如 reg.evaluate_admission）。

from dataclasses import dataclass
from decimal import Decimal


# 老師需求 T-05：每學期最多 18 學分（網頁與 Agent 共用這個常數）
# Teacher specification: no student may exceed 18 credits per term. A lower
# individual student_terms.credit_limit still applies (SRS §4.2 rule 5).
MAX_TERM_CREDITS = Decimal('18.0')


# 實際學分上限 = min(個人上限, 18)（老師需求 T-05）。
def effective_credit_limit(limit):
    return min(Decimal(limit), MAX_TERM_CREDITS)


# 檢查資格時的「現況」：已選上、待分發、已修過的課與學分上限。
@dataclass(frozen=True)
class AdmissionState:
    enrolled: list[dict]
    pending: list[dict]
    passed_courses: set[str]
    credit_limit: Decimal


# 目前已占用的學分（初選期間含待分發登記）。
def baseline_credits(baseline, phase):
    rows = baseline.enrolled + (baseline.pending if phase == 'INITIAL' else [])
    return sum({row['id']: row['credits'] for row in rows}.values(), Decimal('0.0'))


# 班別的上課時間是否都落在學生指定的可上課時段內（推薦試排使用）。
def within_availability(meetings, availability):
    return not availability or all(any(
        meeting['weekday'] == slot.weekday and slot.start_time <= meeting['start_time'] and meeting['end_time'] <= slot.end_time
        for slot in availability
    ) for meeting in meetings)


# ★ 選課資格檢查（7 項，依序）：班別開放 → 同課重複 → 已登記 → 先修 → 衝堂 → 18 學分 → 名額（初選為登記人數上限）。
#   單門加選、試排草案、批次確認、初選分發都用這一個函式，所以規則一致。回傳（錯誤代碼, 補充資料）。
def evaluate_admission(term_id, section, baseline, phase, planned=(), *, keep_existing_pending=False):
    """Use the same ordered constraints for one course, a draft, and a batch."""
    # 檢查 1：班別屬於本學期且開放選課
    if section['term_id'] != term_id or not section['is_selectable']:
        return 'SECTION_UNAVAILABLE', None
    # 檢查 2：同一門課不能重複選
    if any(row['course_id'] == section['course_id'] for row in baseline.enrolled):
        return 'ALREADY_ENROLLED', None
    pending = []
    if phase == 'INITIAL':
        # 重送同一班時，先排除該筆待分發登記，以免重複計入。
        pending = [row for row in baseline.pending if not keep_existing_pending or row['id'] != section['id']]
    # 檢查 3：初選期間同一門課不能重複登記（含同一批次中的其他班）
    if any(row['course_id'] == section['course_id'] for row in pending):
        return 'APPLICATION_EXISTS', None
    if any(row['course_id'] == section['course_id'] for row in planned):
        return ('APPLICATION_EXISTS' if phase == 'INITIAL' else 'ALREADY_ENROLLED'), None
    # 檢查 4：先修課程都要已通過
    missing = {row['id'] for row in section['prerequisites']} - baseline.passed_courses
    if missing:
        return 'PREREQUISITE_MISSING', {'missing_course_ids': sorted(missing)}
    # 檢查 5：衝堂（老師需求 T-04）——同一天且時間區間重疊；相鄰時段（一堂結束另一堂開始）不算衝堂
    existing = {row['id']: row for row in [*baseline.enrolled, *pending, *planned]}
    conflicts = sorted({
        row['id'] for row in existing.values() for meeting in row['meetings'] for target in section['meetings']
        if target['weekday'] == meeting['weekday'] and target['start_time'] < meeting['end_time']
        and meeting['start_time'] < target['end_time']
    })
    if conflicts:
        return 'TIME_CONFLICT', {'conflicting_section_ids': conflicts}
    # 檢查 6：總學分不能超過 min(個人上限, 18)（老師需求 T-05）
    credits = section['credits'] + sum((row['credits'] for row in existing.values()), Decimal('0.0'))
    if credits > baseline.credit_limit:
        return 'CREDIT_LIMIT_EXCEEDED', {'total_credits': str(credits), 'credit_limit': str(baseline.credit_limit)}
    # 檢查 7：還有名額。初選不檢查名額（等分發時才決定），改檢查本班的初選登記人數上限；
    #   學生重送自己已登記的同一班不算新登記。
    if phase != 'INITIAL':
        if section['remaining'] <= 0:
            return 'SECTION_FULL', None
    elif (section.get('application_limit') is not None
          and not any(row['id'] == section['id'] for row in baseline.pending)
          and section['application_count'] >= section['application_limit']):
        return 'APPLICATION_LIMIT_REACHED', {'application_count': section['application_count'],
                                             'application_limit': section['application_limit']}
    return None, None
