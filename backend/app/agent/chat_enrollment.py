"""Local rules for complete Chinese commands, request fingerprints and section choices."""
# 【檔案用途】中文「完整」加退選指令的本機規則，例如「我要加選 CS101 A 班」「幫我取消登記 EE101」。
#   parse_command 把這類句子直接轉成意圖（不必呼叫模型），之後和其他句子一樣交給選課 Agent
#   （registration_agent.py）找班別、把關、寫入。另含重送指紋與「部分符合要先選班」的共用規則。
# 【呼叫者】agent/chat.py 的 handle_chat()、agent/registration_agent.py

import hashlib
import re
from dataclasses import dataclass
from unicodedata import normalize

from ..services import registration as reg
from ..core.catalog_data import normalize_name, school_prefix
from ..core.db import SessionLocal
from ..core.errors import DomainError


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
    # 「登記」「初選」指的是初選登記：登記只在初選期間送出，取消登記只取消待分發的登記，
    # 都不會變動加退選的正式課表（不是初選期間時 registration_agent 不做任何變更）。
    initial_only = (match['action'] != '加選' if operation == 'add' else '登記' in normalized) or '初選' in normalized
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


# 只有唯一完全符合的班別才能直接送出；學生點選的班別必須在列出的候選中（中英文共用）。
def resolve_choice(exact, partial, selected):
    """Only one exact match can be submitted without an explicit section selection."""
    candidates = exact or partial
    if selected is not None:
        if selected not in candidates[:5]:
            raise DomainError(409, 'CHAT_CHOICE_INVALID', '班別已變動，請重新查詢並選擇。')
        return selected
    return exact[0] if len(exact) == 1 else None
