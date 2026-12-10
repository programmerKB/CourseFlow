"""LangGraph assistant for student queries and selection previews.

Free-form questions are planned by the local Llama 3.2 3B model (see ``llama``). The model only
proposes a structured plan; every field it fills must be grounded in the student's message, and
the read-only tools below run the plan against PostgreSQL.
"""
# 【檔案用途】查詢助理（中英文共用），也是 /api/v1/chat 的總入口（handle_chat）。
#   中文或英文的加退選請求 → registration_agent（選課 Agent）；其他問題 → 本檔的 LangGraph，用學生的語言回答。
# 【LangGraph 流程】intent（classify：產生查詢計畫）→ read_tools（execute：只讀工具查資料庫）→ 結束
# 【安全設計】Llama 只「提議」計畫；學生原句沒提到的欄位一律刪除（ground_plan），查詢用唯讀帳號。
# 【呼叫者】api/chat.py 的 chat()、chat_voice()

import asyncio
import json
import logging
import re
import time
from datetime import datetime, time as local_time, timezone
from typing import Literal, TypedDict, Any
from urllib.parse import urlencode
from uuid import UUID

from httpx import TimeoutException
from langgraph.graph import StateGraph, START, END
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from starlette.concurrency import run_in_threadpool
from ..core.catalog_data import (DEPARTMENTS, ENGLISH_ALIASES, ENGLISH_DEPARTMENTS, SCHOOLS, department_names, normalize_name,
                                 school_code, school_prefix)
from .chat_enrollment import CLASS_NUMBER, existing_response, fingerprint, normalize_section_no, parse_command
from .chat_sources import source
from .privacy import redact
from ..core.config import settings
from ..core.db import SessionLocal, public_engine
from ..core.errors import DomainError
from ..core.models import CourseAlias, Department, Student
from .roadmap_data import TRACKS
from . import i18n, registration_agent
from ..llm import llama
from . import recommendation, roadmap
from ..services import registration as reg

log = logging.getLogger('courses.agent')
GRAPH_NAME = 'course_assistant'
RULES_VERSION = 'SRS-4.0'
# 選課規則與「助理無法使用」的中文說明（文字放在 i18n.py，中英文一起維護）。
RULES = i18n.RULES_TEXT['zh']
UNAVAILABLE_MESSAGES = i18n.UNAVAILABLE['zh']
# 初選登記狀態的顯示名稱（不在回覆中直接顯示 ACCEPTED 這類代碼）。
APPLICATION_STATUS = {
    'zh': {'PENDING': '待分發', 'ACCEPTED': '錄取', 'REJECTED': '未錄取', 'CANCELLED': '已取消'},
    'en': {'PENDING': 'pending', 'ACCEPTED': 'accepted', 'REJECTED': 'not accepted', 'CANCELLED': 'cancelled'},
}


# Llama 產生的「查詢計畫」格式：要用哪個工具（查課、課表、推薦…）與查詢條件（系所、星期、時段、門數）。
class Plan(BaseModel):
    mode: Literal['simple_chat', 'sql_query', 'student_query', 'recommendation', 'clarify'] = 'simple_chat'
    tool: Literal['rules', 'status', 'courses', 'timetable', 'applications', 'my_selections', 'eligibility', 'recommend',
                  'action', 'privacy', 'greeting', 'clarify'] = 'rules'
    keyword: str | None = Field(default=None, max_length=100)
    section_no: str | None = None
    department: str | None = Field(default=None, max_length=100)
    department_id: str | None = None
    school_code: str | None = Field(default=None, max_length=32)
    topic_code: str | None = Field(default=None, max_length=64)
    weekday: int | None = Field(default=None, ge=1, le=7)
    has_seats: bool = False
    sort: Literal['code', 'remaining', 'title'] = 'code'
    limit: int = Field(default=20, ge=1, le=20)
    term_id: str | None = None
    topic: str | None = Field(default=None, max_length=100)
    track_code: str | None = Field(default=None, max_length=64)
    additional_keywords: list[str] = Field(default_factory=list, max_length=8)
    target_count: int = Field(default=3, ge=1, le=5)
    available_times: list[recommendation.AvailableTime] = Field(default_factory=list, max_length=14)
    availability_unclear: bool = False


# LangGraph 狀態：在 intent、read_tools 兩個節點之間傳遞的資料（資料庫連線、使用者、訊息、計畫、結果）。
class State(TypedDict, total=False):
    db: Any
    user: dict
    message: str
    term_id: str | None
    request_id: str
    plan: Plan
    llm: dict
    result: dict
    tools: list
    count: int
    track_code: str | None
    language: Literal['en', 'zh']


# 模型服務無法使用時回 503 CHAT_UNAVAILABLE，附「課程查詢」「我的課表」連結讓學生改用網頁。
def unavailable(term_id, reason_code='CHAT_FAILED'):
    return DomainError(503, 'CHAT_UNAVAILABLE', UNAVAILABLE_MESSAGES[reason_code] + '請先使用課程查詢或我的課表。',
                       {'mode': 'unavailable', 'reason_code': reason_code,
                        'sources': [source(term_id), source(title='我的課表', url='/timetable')]})


# 檢查學期：有設定公開學期（115-1）時，只接受這個學期，其他 ID 回 404。
def resolve_term_id(term_id):
    public_term_id = settings.public_initial_term_id
    if public_term_id and term_id and term_id != public_term_id:
        raise DomainError(404, 'TERM_NOT_FOUND', '找不到公開學期。')
    return term_id or public_term_id or None


# 把例外（逾時、連不上、模型輸出錯誤…）轉成固定的原因代碼，例如 LLAMA_TIMEOUT，方便顯示與記錄。
def failure_reason(error):
    # Follow wrapped errors without logging their contents.
    for _ in range(8):
        if isinstance(error, (TimeoutError, TimeoutException)):
            return 'LLAMA_TIMEOUT'
        if isinstance(error, llama.LlamaError):
            return error.reason_code if error.reason_code in UNAVAILABLE_MESSAGES else 'CHAT_FAILED'
        error = error.__cause__ or error.__context__
        if error is None:
            break
    return 'CHAT_FAILED'


# 從中文訊息找出「星期X / 週X」，回傳 1（週一）到 7（週日）。
def mentioned_weekday(message):
    match = re.search(r'(?:星期|[週周])([一二三四五六日天])', message)
    return '一二三四五六日天'.index(match[1]) % 7 + 1 if match and match[1] != '天' else (7 if match else None)


DEPARTMENT_ADVICE = re.compile(
    r'(?:我是\s*)?(?P<department>[\u4e00-\u9fffA-Za-z]{1,28}(?:系|所))\s*(?:的?學生)?'
    r'[\s,，:：。]*?(?:請\s*)?(?:(?:給我|提供給我|想要)\s*)?(?:(?:修課|選課)建議|推薦課程)'
    r'[\s。?!？！]*'
)
MY_SELECTIONS = re.compile(
    r'(?:請問\s*)?(?:我(?:剛剛|剛才|目前|已經)(?:選了|加選了|登記了)(?:什麼(?:課(?:程)?)?|哪(?:些|幾門)課(?:程)?)'
    r'|(?:查詢|查一下)?\s*我的選課紀錄)[\s。?!？！]*'
)
ELIGIBILITY_QUESTION = re.compile(
    r'(?:請問\s*)?(?:我(?:現在)?(?:能|可(?:以)?)(?:加選|修(?![過改]))\s*(?P<target>.{1,100}?)'
    r'|(?P<before>.{1,100}?)\s*(?:可(?:以)?|能)(?:加選|修(?![過改])))(?:嗎[?。？]?|[?？])'
)
WEEKDAY_COURSE_SEARCH = re.compile(
    r'(?:請\s*)?(?:幫我\s*)?(?:找|查詢|查|列出)\s*(?:這學期\s*)?'
    r'(?P<weekday>(?:星期|[週周])[一二三四五六日天])\s*'
    r'(?:還|仍|尚)?有\s*(?:空位|名額)\s*的\s*'
    r'(?P<department>.{1,100}?)\s*(?:的\s*)?課(?:程)?[\s。?!？！]*'
)
DEPARTMENT_NAMES = frozenset(
    alias
    for group, (code, title, _) in DEPARTMENTS.items()
    for alias in department_names(code, title, group.split('-', 1)[0])
)
KNOWN_DEPARTMENTS = frozenset(normalize_name(name).replace('台', '臺') for name in DEPARTMENT_NAMES)
ENGLISH_DEPARTMENT_NAMES = tuple(sorted({name for names in ENGLISH_DEPARTMENTS.values() for name in names},
                                        key=lambda name: (-len(name), name)))
ENGLISH_QUERIES = (
    ('applications', re.compile(r'\b(?:allocation results?|initial registration results?|'
                                r'(?:my|own) (?:pending |initial |course )?(?:applications|registrations)|'
                                r'which courses? (?:was i|did i get) (?:assigned|accepted))\b', re.I)),
    ('my_selections', re.compile(r'\b(?:(?:what|which courses?) (?:have|did) i '
                                r'(?:select|choose|add|register for|enroll in)|my (?:course )?selections)\b', re.I)),
    ('recommend', re.compile(r'\b(?:recommend\w*|suggest\w*|research (?:topic|direction|field)|'
                             r'(?:study|learning|course) (?:path|roadmap|plan)|roadmap|'
                             r'(?:what|which) courses? should i (?:take|study)|course advice)\b', re.I)),
    ('status', re.compile(r'\b(?:when (?:does|is|do|can)|(?:registration|add/drop) '
                          r'(?:dates|hours|deadline|phase|status)|current (?:registration )?phase)\b', re.I)),
    ('timetable', re.compile(r"\b(?:timetable|my schedule|my credits|my (?:enrolled )?(?:courses|classes)|"
                             r"do i have (?:any )?(?:class|classes)|whose schedule)\b", re.I)),
    ('courses', re.compile(r'\b(?:(?:find|search|list|show|look up|which|what).{0,100}\b'
                           r'(?:courses?|classes|sections?|seats?)|courses? on|open seats|remaining seats)\b', re.I)),
)


def english_query_tool(message):
    if registration_agent.EXPLICIT.search(message) or registration_agent.QUESTION.search(message) and re.search(
            r'\b(?:add|drop|cancel|enroll|take|register|withdraw)\b', message, re.I):
        return None
    if roadmap.wants_plan(message):
        return 'recommend'
    return next((tool for tool, pattern in ENGLISH_QUERIES if pattern.search(message)), None)


# 固定句型（例如「星期三有哪些課」）不必問模型，直接組出查詢計畫。
def local_plan(message):
    # Match only complete, explicit questions so extra constraints reach the model.
    message = recommendation.normalize_keyword(message)
    match = WEEKDAY_COURSE_SEARCH.fullmatch(message)
    if match:
        department, school = school_prefix(normalize_name(match['department']))
        if department in DEPARTMENT_NAMES:
            return Plan(mode='sql_query', tool='courses', department=department, school_code=school,
                        weekday=mentioned_weekday(match['weekday']), has_seats=True)
    if MY_SELECTIONS.fullmatch(message):
        return Plan(mode='student_query', tool='my_selections')
    match = DEPARTMENT_ADVICE.fullmatch(message)
    if match:
        return Plan(mode='recommendation', tool='recommend', department=match['department'])
    if re.fullmatch(r'(?:我)?(?:不想|不要|不用|不必|不會|別)(?:\s*幫我)?\s*加選.*', message):
        return Plan(mode='student_query', tool='action')
    match = ELIGIBILITY_QUESTION.fullmatch(message)
    if match:
        target = (match['target'] or match['before']).strip()
        if target in ('這門課', '這門', '它', '那門課'):
            return Plan(mode='student_query', tool='action')
        keyword, section = course_filter(target, target)
        return Plan(mode='student_query', tool='eligibility', keyword=keyword, section_no=section)
    return None


# 讀出「推薦 N 門」的門數；沒寫時預設 3 門。
def requested_count(message):
    counts = named_counts(message)
    return min(counts) if counts else 3


# 研究方向的固定說法（例如「幫我試排」）直接組出試排計畫，門數必須是 1–5。
def local_roadmap_plan(message, code):
    message = recommendation.normalize_keyword(message)
    count = requested_count(message)
    if not 1 <= count <= 5:
        return Plan(mode='clarify', tool='clarify')
    windows = message_windows(message)
    if windows is None or len(windows) > 14:
        return Plan(mode='clarify', tool='clarify', availability_unclear=True)
    return Plan(mode='recommendation', tool='recommend', track_code=code, target_count=count,
                available_times=windows, has_seats=bool(SEATS.search(message)))


# 測試替身（CHAT_STUB=true）：用關鍵字規則代替 Llama 產生計畫，讓測試結果固定。
def stub_plan(message):
    # Test-only deterministic replacement for the model; execution uses the same graph/tools.
    if registration_agent.is_english(message):
        tool = english_query_tool(message) or 'rules'
        department = mentioned_department(message)
        course = registration_agent.COURSE_CODE.search(message)
        keyword = course[1] if course else next((name for name in ENGLISH_COURSE_NAMES
                                                 if re.search(rf'\b{re.escape(name)}\b', message, re.I)), None)
        topic = re.search(r'\b(?:about|related to|topic is) ([^,.?]+)', message, re.I)
        if topic is None and not department:
            topic = re.search(r'\bfor ([^,.?]+)', message, re.I)
        constraints = local_roadmap_plan(message, None) if tool == 'recommend' else None
        if constraints is not None and constraints.tool == 'clarify':
            return constraints
        keyword, section = course_filter(keyword, message)
        return Plan(mode=MODE_BY_TOOL[tool], tool=tool, keyword=keyword, section_no=section,
                    topic_code=topic_filter(message) if tool == 'courses' else None,
                    department=department,
                    school_code=roadmap.mentioned_school(message), weekday=next(iter(named_weekdays(message)), None),
                    has_seats=bool(OPEN_SEATS.search(message)), sort=query_sort(message),
                    topic=topic[1][:100] if topic and tool == 'recommend' else None,
                    target_count=constraints.target_count if constraints else 3,
                    available_times=constraints.available_times if constraints else [])
    if re.search('他人|別人|其他同學|student\\d', message, re.I):
        return Plan(mode='student_query', tool='privacy')
    if re.search(r'推薦|修課建議|研究方向|試排|幫我選', message) and not re.search('退選|取消登記', message):
        constraints = local_roadmap_plan(message, None)
        if constraints.tool == 'clarify':
            return constraints
        topic = next((m[0] for m in re.finditer(r'大型?語言模型|LLM|large language models?', message, re.I)), '')
        if not topic:
            subject = re.search(r'研究方向(?:是|為|[:：])\s*([^，。,、\n]+?)(?=\s*(?:[，。,、\n]|請|幫我|推薦|$))', message)
            if not subject:
                subject = re.search(r'推薦\s*([^，。,、\n]+?)(?:相關|領域|方向)', message)
            topic = subject[1].strip() if subject else ''
        return constraints.model_copy(update={'topic': topic[:100] or None})
    if re.search('幫我.*(退選|加選|登記)|替我.*(退選|加選)', message):
        return Plan(mode='student_query', tool='action')
    if re.search(r'課表|(?:星期|[週周]).有課', message):
        return Plan(mode='student_query', tool='timetable', weekday=mentioned_weekday(message))
    if re.search('結果|我的登記', message):
        return Plan(mode='student_query', tool='applications')
    if re.search('時間|日期|何時|截止|階段', message):
        return Plan(tool='status')
    if re.search('規則|立刻|馬上|初選.*(嗎|流程)', message):
        return Plan(tool='rules')
    keyword = next((x for x in ['資料庫設計', '程式設計', '資料結構', '電子學', '電路學', '計算機網路'] if x in message), None)
    keyword, section = course_filter(keyword, message)
    day = mentioned_weekday(message)
    return Plan(mode='student_query' if re.search('能.*加選|可.*加選|資格', message) else 'sql_query',
                tool='eligibility' if re.search('能.*加選|可.*加選|資格', message) else 'courses', keyword=keyword,
                section_no=section, topic_code=topic_filter(message), school_code=roadmap.mentioned_school(message),
                weekday=day, department=mentioned_department(message), sort=query_sort(message),
                has_seats=bool(re.search('空位|名額|餘額', message)))


# ---- local model query planner -----------------------------------------------------------------
PLAN_TOOLS = ('rules', 'status', 'courses', 'eligibility', 'timetable', 'applications', 'my_selections',
              'recommend', 'action', 'privacy', 'greeting', 'clarify')
MODE_BY_TOOL = {'rules': 'simple_chat', 'greeting': 'simple_chat', 'status': 'simple_chat', 'courses': 'sql_query',
                'eligibility': 'student_query', 'timetable': 'student_query', 'applications': 'student_query',
                'my_selections': 'student_query', 'action': 'student_query', 'privacy': 'student_query',
                'recommend': 'recommendation', 'clarify': 'clarify'}
CLOCK = {'type': 'string', 'pattern': '^([01][0-9]|2[0-3]):[0-5][0-9]$'}
PLAN_SCHEMA = {
    'type': 'object',
    'properties': {
        'tool': {'type': 'string', 'enum': list(PLAN_TOOLS)},
        'keyword': {'type': ['string', 'null']},
        'department': {'type': ['string', 'null']},
        'school_code': {'type': ['string', 'null'], 'enum': ['NTU', 'NTNU', 'NTUST', None]},
        'weekday': {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 7},
        'has_seats': {'type': 'boolean'},
        'sort': {'type': 'string', 'enum': ['code', 'remaining', 'title']},
        'topic': {'type': ['string', 'null']},
        'track_code': {'type': ['string', 'null'], 'enum': [*TRACKS, None]},
        'target_count': {'type': 'integer', 'minimum': 1, 'maximum': 5},
        'available_times': {'type': 'array', 'maxItems': 14, 'items': {
            'type': 'object', 'properties': {'weekday': {'type': 'integer', 'minimum': 1, 'maximum': 7},
                                             'start_time': CLOCK, 'end_time': CLOCK},
            'required': ['weekday', 'start_time', 'end_time']}},
    },
    'required': ['tool', 'keyword', 'department', 'school_code', 'weekday', 'has_seats', 'sort', 'topic',
                 'track_code', 'target_count', 'available_times'],
}
PLANNER_PROMPT = """You turn ONE Traditional Chinese or English message from a university student into a query plan for a course-registration assistant in Taiwan.
Return only a JSON object. Never answer the student, never write SQL, never invent course names. Copy words exactly as the student wrote them; leave a field null, false or empty when the student did not say it.

Choose tool by what the student wants:
- recommend: which courses to take, what to study, course suggestions, a study path, or a trial schedule (試排) for a research topic, field, direction or department. "該修什麼課", "要修哪些課", "推薦", "修課建議" are recommend.
- eligibility: whether the student can/may take or add ONE named course ("我可以修X嗎", "我能加選X嗎").
- courses: list or look up course sections by course name/code, department, school, weekday, open seats or remaining seats.
- timetable: the student's own timetable or whether they have class on a day.
- my_selections: which courses the student has selected or registered so far.
- applications: the student's initial-registration (初選) results or allocation result.
- status: dates, deadlines or the current phase of this term.
- rules: how registration works (allocation, conflicts, credit limit, add/drop rules) and anything not about courses (weather, chit-chat).
- action: the student tells you to drop, cancel or add a course for them.
- privacy: the student asks about another student's data.
- greeting: only a greeting such as 你好.
- clarify: wants advice but names no topic, field, department or course ("我該修什麼？", "有什麼建議").

Fields:
- keyword: a course name or course code the student named (e.g. 資料結構, CS101). Not a department, field or topic.
- department: department as written (電子系, 電機所), only if named.
- school_code: NTU (臺大/台大), NTNU (師大), NTUST (臺科大/台科大), only if named.
- weekday: 1-7 (Monday/週一/星期一 = 1 ... Sunday/週日 = 7), only if a day is named.
- has_seats: true only if the student asks for open seats (空位/名額/餘額).
- sort: "remaining" if they want the most remaining seats, "title" for by-name order, otherwise "code".
- topic: for recommend, the research topic or field words from the message (機器學習, 晶片設計, 影像處理).
- track_code: a code from Context.tracks only when the topic plainly names that track.
- target_count: how many courses they want, 1-5; 3 if not stated.
- available_times: for recommend, each day/time window the student named; whole day 00:00-23:59, morning 08:00-12:00, afternoon 13:00-18:00, evening 18:00-22:00.
- When Context.selected_track_code is set, the student is continuing that research track: use recommend and read only the new count, days, times and school.

Examples (keys not shown are null, false, "code", 3 or []):
"初選登記完會立刻選上嗎？" -> {"tool":"rules"}
"程式設計還有空位嗎" -> {"tool":"courses","keyword":"程式設計","has_seats":true}
"哪個班剩餘名額最多" -> {"tool":"courses","sort":"remaining"}
"我可以修計算機網路嗎" -> {"tool":"eligibility","keyword":"計算機網路"}
"我想做機器人，要修哪些課？" -> {"tool":"recommend","topic":"機器人","track_code":"control_robotics"}
"推薦一門跟訊號處理有關、星期五上午的課" -> {"tool":"recommend","topic":"訊號處理","track_code":"signal_sensing","target_count":1,"available_times":[{"weekday":5,"start_time":"08:00","end_time":"12:00"}]}
"有什麼建議嗎" -> {"tool":"clarify"}
"幫我退選電子學" -> {"tool":"action","keyword":"電子學"}
"Show my initial registration results" -> {"tool":"applications"}
"What have I selected so far?" -> {"tool":"my_selections"}
"Which computer science courses at NTUST have seats on Friday?" -> {"tool":"courses","department":"computer science","school_code":"NTUST","weekday":5,"has_seats":true}
"Build a trial schedule of two Edge AI courses on Friday afternoon" -> {"tool":"recommend","topic":"Edge AI","track_code":"edge_ai","target_count":2,"available_times":[{"weekday":5,"start_time":"13:00","end_time":"18:00"}]}
"""
CHINESE_DAY_PREFIX = r'(?:星期|禮拜|[週周])'
CHINESE_DAY_NAME = r'[一二三四五六日天]'
ENGLISH_DAY_NAME = (r'(?:mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:r|rs|rsday)?|fri(?:day)?|'
                    r'sat(?:urday)?|sun(?:day)?)s?')
CHINESE_DAY = re.compile(rf'{CHINESE_DAY_PREFIX}({CHINESE_DAY_NAME})')
ENGLISH_DAY = re.compile(rf'\b({ENGLISH_DAY_NAME})\b', re.I)
CHINESE_DAY_RANGE = re.compile(rf'{CHINESE_DAY_PREFIX}({CHINESE_DAY_NAME})\s*(?:到|至|[-~～–—])\s*'
                               rf'{CHINESE_DAY_PREFIX}?({CHINESE_DAY_NAME})')
ENGLISH_DAY_RANGE = re.compile(rf'\b({ENGLISH_DAY_NAME})\s*(?:through|thru|to|[-–—])\s*({ENGLISH_DAY_NAME})\b', re.I)
WEEKDAYS = re.compile(r'平日|週間|\bweekdays?\b', re.I)
WEEKEND = re.compile(r'[週周]末|\bweekends?\b', re.I)
DAILY = re.compile(r'每天|每日|\b(?:every day|any day|all days|daily)\b', re.I)
ENGLISH_DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
CHINESE_DAYS = {day: index + 1 for index, day in enumerate('一二三四五六日')} | {'天': 7}
# 門數：「兩門」「3 堂」「一個 RF 的課」，英文 "two courses"、"two Edge AI courses"（數字和 courses 之間可夾幾個字）。
COUNT = re.compile(r'(\d+|[一兩二三四五六七八九十])\s*(?:門|堂|個(?=[^，,。、；;？?！!]{0,10}課))|'
                   r'\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:[A-Za-z][\w/&+-]*\s+){0,4}?'
                   r'(?:courses?|classes|subjects?)\b', re.I)
NUMBERS = {'一': 1, '兩': 2, '二': 2, '三': 3, '四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9, '十': 10,
           'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9,
           'ten': 10}
# 每個子句各自配對星期和時段。句號與轉折分開處理，避免把後一句的「沒空」套到前一句。
TIMING_SENTENCE = re.compile(r'[。.!?！？;；\n]|但是|不過|可是|但|\bbut\b', re.I)
CLAUSE = re.compile(r'([，,、/]|以及|還有|與|和|跟|及|或|\b(?:and|or|plus)\b|(?=除了|\bexcept\b))', re.I)
SPOKEN_CLOCK = r'(?:(?:上午|早上|中午|下午|晚上|夜間)\s*)?\d{1,2}\s*[點时時](?:\s*(?:半|\d{1,2}\s*分))?'
ENGLISH_CLOCK = r'\d{1,2}(?::\d{2})?\s*[ap]m'
CLOCK_TOKEN = rf'(?:{ENGLISH_CLOCK}|{SPOKEN_CLOCK}|\d{{1,2}}:\d{{2}})'
CLOCK_RANGE = re.compile(rf'(?<![\d:])({CLOCK_TOKEN})\s*(?:[-~～–—到至]|to)\s*({CLOCK_TOKEN})(?![\d:])', re.I)
INCOMPLETE_CLOCK = re.compile(r'\d{1,2}\s*(?::\d{2}|[點时時]|[ap]m\b)', re.I)
BARE_CLOCK_RANGE = re.compile(r'(?<!\d)\d{1,2}\s*(?:[-~～–—到至]|\bto\b)\s*\d{1,2}(?!\d)', re.I)
BUSY_DAY = re.compile(r"沒空|沒時間|不行|不能|無法|不要|不排|不選|不方便|有事|除了|以外|"
                      r"\b(?:not|except|busy|no\s+(?:time|classes|courses)|cannot|"
                      r"can['’]?t|unavailable)\b", re.I)
FREE_DAY = re.compile(r'有空|可(?:以)?上課|都(?:可以|行)|只(?:能|排)|\b(?:available|free|can attend|only)\b', re.I)
# 承接前面的「週」或「星期」，例如「週二、四下午」。不把「四門課」讀成週四。
CHINESE_DAY_CONTINUATION = re.compile(
    rf'^\s*({CHINESE_DAY_NAME})(?=\s*(?:$|(?:的|在|於)?(?:上午|早上|中午|下午|晚上|夜間|全天|整天|全日)|'
    r'\d{1,2}\s*(?:[:點时時]|[ap]m\b|[-~～–—到至])|'
    r'(?:都|也)?(?:有空|沒空|沒時間|有事|可以|不行|不能|無法|不要|不排|不選|不方便|以外)))', re.I)
WHOLE_DAY = (local_time.min, local_time(23, 59))
PART_OF_DAY = ((re.compile(r'全天|整天|全日|\ball\s+day\b', re.I), '00:00', '23:59'),
               (re.compile(r'上午|早上|morning', re.I), '08:00', '12:00'),
               (re.compile(r'中午|\bnoon\b', re.I), '12:00', '13:30'),  # not the noon in afternoon
               (re.compile(r'下午|afternoon', re.I), '13:00', '18:00'),
               (re.compile(r'晚上|夜間|evening|night', re.I), '18:00', '22:00'))
SEATS = re.compile(r'空位|名額|餘額|seats?|vacanc', re.I)
OPEN_SEATS = re.compile(r'空位|有名額|有餘額|\b(?:open|available|have|still have) seats?\b|vacanc', re.I)
ENGLISH_COURSE_NAMES = tuple(sorted({name for names in ENGLISH_ALIASES.values() for name in names},
                                    key=lambda name: (-len(name), name)))
GENERIC_KEYWORDS = frozenset({'課', '課程', '課表', '名額', '空位', '剩餘名額', '截止時間', '初選結果', '學分上限',
                              'course', 'courses', 'class', 'classes'})


# 模型給的值轉成整數；布林值、清單、物件都不算整數。
def as_int(value):
    """An integer from the model, or None. Booleans, lists and objects are not integers."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# 只接受字串，其他型別回 None。
def as_text(value):
    return value if isinstance(value, str) else None


# 名稱正規化（全半形統一、「台」改「臺」），比對系所名稱時使用。
def squash(value):
    return normalize_name(value or '').replace('台', '臺')


# 防捏造：模型給的文字必須真的出現在學生原句裡才採用。
def grounded(value, message):
    """Return the model's text only when the student actually wrote it."""
    value = (value or '').strip() if isinstance(value, str) else ''
    return value if value and squash(value) in squash(message) else None


# 列出單一天、日期範圍或「平日／週末」所涵蓋的星期。
def named_weekdays(message):
    def english_day(day):
        return ENGLISH_DAYS.index(day[:3].lower()) + 1

    days = {CHINESE_DAYS[day] for day in CHINESE_DAY.findall(message)}
    days.update(english_day(day) for day in ENGLISH_DAY.findall(message))
    spans = [(CHINESE_DAYS[start], CHINESE_DAYS[end]) for start, end in CHINESE_DAY_RANGE.findall(message)]
    spans.extend((english_day(start), english_day(end)) for start, end in ENGLISH_DAY_RANGE.findall(message))
    for start, end in spans:
        days.update((start - 1 + offset) % 7 + 1 for offset in range((end - start) % 7 + 1))
    if WEEKDAYS.search(message):
        days.update(range(1, 6))
    if WEEKEND.search(message):
        days.update((6, 7))
    if DAILY.search(message):
        days.update(range(1, 8))
    return days


# 列出訊息中提到的所有「門數」數字。
def named_counts(message):
    counts = set()
    for digit, word in COUNT.findall(message):
        token = (digit or word).lower()
        counts.add(int(token) if token.isdigit() else NUMBERS[token])
    return counts


def clock(value, clause):
    if value.endswith(('am', 'pm')):
        value = value.replace(' ', '')
        format_string = '%I:%M%p' if ':' in value else '%I%p'
        return datetime.strptime(value, format_string).time()
    spoken = re.fullmatch(r'(上午|早上|中午|下午|晚上|夜間)?\s*(\d{1,2})\s*[點时時]'
                          r'(?:\s*(半|\d{1,2})\s*分?)?', value)
    if spoken:
        period, hour, minute = spoken.groups()
        period = period or next(iter(re.findall(r'上午|早上|中午|下午|晚上|夜間', clause)), None)
        hour = int(hour)
        if period in ('下午', '晚上', '夜間') and hour < 12:
            hour += 12
        return local_time(hour, 30 if minute == '半' else int(minute or 0))
    return local_time.fromisoformat(value.zfill(5))


def clause_times(clause, *, has_day):
    ranges = CLOCK_RANGE.findall(clause)
    unmatched = CLOCK_RANGE.sub('', clause)
    if INCOMPLETE_CLOCK.search(unmatched) or (has_day and BARE_CLOCK_RANGE.search(unmatched)):
        raise ValueError('A schedule range needs a start and an end')
    if ranges:
        times = [(clock(start, clause), clock(end, clause)) for start, end in ranges]
        if any(start >= end for start, end in times):
            raise ValueError('A schedule range must end on the same day, after it starts')
        return times
    return [(local_time.fromisoformat(start), local_time.fromisoformat(end))
            for pattern, start, end in PART_OF_DAY if pattern.search(clause)]


def assign_windows(calendar, days, windows):
    for day in days:
        calendar.setdefault(day, set()).update(windows)


def subtract_windows(windows, excluded):
    for start, end in excluded:
        remaining = []
        for lower, upper in windows:
            if lower < start:
                remaining.append((lower, min(upper, start)))
            if end < upper:
                remaining.append((max(lower, end), upper))
        windows = remaining
    return set(windows)


def message_windows(message):
    """Parse availability from the original request. None means the student needs to clarify."""
    message = re.sub(r'\b([ap])\.m\.?(?=\W|$)', r'\1m', recommendation.normalize_keyword(message))
    available, excluded = {}, {}
    for sentence in TIMING_SENTENCE.split(message):
        pending, last, seen = set(), set(), set()
        exclusions = []
        excluding = False
        pending_free = False
        chinese_day_list = False
        clauses = CLAUSE.split(sentence)
        for index in range(0, len(clauses), 2):
            clause = clauses[index]
            days = named_weekdays(clause)
            shorthand = CHINESE_DAY_CONTINUATION.match(clause) if chinese_day_list and not days else None
            if shorthand:
                days.add(CHINESE_DAYS[shorthand[1]])
            if clause.strip():
                chinese_day_list = bool(shorthand or CHINESE_DAY.search(clause))
            free = FREE_DAY.search(clause)
            try:
                times = clause_times(clause, has_day=bool(days or pending or last))
            except ValueError:
                return None
            if BUSY_DAY.search(clause):
                targets = (pending | days) or last
                if pending_free or pending & days:
                    # A separate exclusion does not negate an explicitly available day.
                    assign_windows(available, pending, seen if not pending_free and len(seen) == 1 else [WHOLE_DAY])
                    targets = days or targets
                if times and not targets:
                    return None
                excluding = bool(targets)
                if excluding:
                    exclusions.append((targets, times))
                pending, last = set(), set()
                pending_free = False
                continue
            if excluding and (days or times) and not free:
                connector = clauses[index - 1]
                if not times or connector not in ('', '，', ','):
                    last_days, last_times = exclusions[-1]
                    if days and times and last_times:
                        exclusions.append((days, times))
                    else:
                        exclusions[-1] = (last_days | days, times or last_times)
                    continue
            if days or times:
                excluding = False
            pending.update(days)
            pending_free = pending_free or bool(free and days)
            if times:
                seen.update(times)
                targets = pending or last
                if not targets:
                    return None
                assign_windows(available, targets, times)
                last, pending = targets, set()
                pending_free = False
            elif days and free and (named_weekdays(clause[:free.start()]) or (
                    shorthand and shorthand.end() <= free.start())):
                # A suffix such as "Tuesday only" closes the list. A prefix such as "available
                # Tuesday" leaves it open for a shared time in "and Thursday afternoon".
                assign_windows(available, pending, [WHOLE_DAY])
                last, pending = pending, set()
                pending_free = False
        assign_windows(available, pending, seen if len(seen) == 1 else [WHOLE_DAY])
        for days, times in exclusions:
            assign_windows(excluded, days, times or [WHOLE_DAY])

    if excluded and not available:
        assign_windows(available, range(1, 8), [WHOLE_DAY])
    windows = [recommendation.AvailableTime(weekday=day, start_time=start, end_time=end)
               for day, times in sorted(available.items())
               for start, end in sorted(subtract_windows(times, sorted(excluded.get(day, ()))))]
    # An empty list means the student gave no time constraints. If all windows were ruled out,
    # ask for new times instead of handing an unrestricted draft to the student.
    return None if not windows and excluded else windows


# 確認模型給的系所名稱是課庫中真的存在的系所別名。
def known_department(value):
    """A department alias from the catalog (電子系, 電機所, ...), without a school prefix."""
    name = school_prefix(normalize_name(value or ''))[0]
    if name in {normalize_name(entry) for entry in ENGLISH_DEPARTMENT_NAMES}:
        return name
    return name if name and not name.isascii() and squash(name) in KNOWN_DEPARTMENTS else None


# 找出訊息中提到的系所名稱（有多個時取最長、最具體的）。
def mentioned_department(message):
    compact = squash(message)
    found = [name for name in DEPARTMENT_NAMES if not name.isascii() and squash(name) in compact]
    return max(found, key=len) if found else next((name for name in ENGLISH_DEPARTMENT_NAMES
                                                   if re.search(rf'\b{re.escape(name)}\b', message, re.I)), None)


def query_sort(message):
    if re.search(r'最多.*(?:名額|空位)|(?:名額|空位).*最多|\b(?:most|sort by|order by) (?:remaining )?seats\b',
                 message, re.I):
        return 'remaining'
    if re.search(r'按(?:課名|名稱)|\b(?:sort by|order by|by) (?:course )?(?:title|name)\b', message, re.I):
        return 'title'
    return 'code'


def course_filter(keyword, message):
    signals = registration_agent.analyze(message, i18n.language_of(message))
    named_section = CLASS_NUMBER.search(recommendation.normalize_keyword(message).rstrip('。?!？！'))
    section = signals.sections[0] if len(signals.sections) == 1 else None
    if named_section and len(signals.sections) <= 1:
        section = section or next(value for value in named_section.groups() if value is not None)
        keyword = CLASS_NUMBER.sub('', keyword).strip() if keyword else None
    if len(signals.codes) == 1:
        keyword = signals.codes[0]
        if not signals.sections and keyword[-1].isalpha() and section and section.upper() == keyword[-1]:
            section = None  # Interpret an attached suffix against the selected term's catalog.
    return keyword, section


def topic_filter(message):
    if not re.search(r'主題|相關|\b(?:topic|theme|related to|about)\b', message, re.I):
        return None
    tracks = roadmap.identify_tracks(message)
    return tracks[0] if len(tracks) == 1 else None


# 核心防護：把模型提案轉成 Plan；學生原句沒有支持的系所、學校、星期、門數、時段一律刪除。
def ground_plan(raw, message, *, selected_track=None):
    """Turn the model's proposal into a Plan. Fields the message does not support are dropped."""
    # OpenAI-compatible servers return free JSON, so every field is type-checked before use.
    if not isinstance(raw, dict) or as_text(raw.get('tool')) not in PLAN_TOOLS:
        raise llama.LlamaError('LLAMA_INVALID_OUTPUT')
    tool = raw['tool']
    recommends = tool == 'recommend' or (selected_track in TRACKS and tool not in ('clarify', 'action', 'privacy'))
    available_times = message_windows(message) if recommends else []
    if available_times is None or len(available_times) > 14:
        return Plan(mode='clarify', tool='clarify', availability_unclear=True)
    department = grounded(raw.get('department'), message)
    if department:
        department = school_prefix(normalize_name(department))[0] or None
    school = roadmap.mentioned_school(message)
    keyword = grounded(raw.get('keyword'), message)
    # A small model sometimes puts the department the student named into the keyword slot.
    if keyword and known_department(keyword):
        department, keyword = department or known_department(keyword), None
    if not department and tool in ('courses', 'eligibility', 'recommend'):
        department = mentioned_department(message)
    if keyword and (squash(keyword) in GENERIC_KEYWORDS or CHINESE_DAY.search(keyword) or ENGLISH_DAY.search(keyword)
                    or (department and squash(department) in squash(keyword))
                    or any(squash(name) in squash(keyword) for names in SCHOOLS.values() for name in names)):
        keyword = None
    days = named_weekdays(message)
    weekday = as_int(raw.get('weekday'))
    weekday = weekday if weekday in days else (next(iter(days)) if len(days) == 1 else None)
    topic = grounded(raw.get('topic'), message) if tool == 'recommend' else None
    track = as_text(raw.get('track_code')) if as_text(raw.get('track_code')) in TRACKS else None
    if topic and department and squash(department) in squash(topic):
        topic = None
    if track and not (topic or track in roadmap.identify_tracks(message)):
        track = None
    # 門數以學生原句為準：模型漏填或填錯時改用原句的門數；原句的門數超出 1–5 則請學生重說。
    named = named_counts(message)
    counts = sorted(value for value in named if 1 <= value <= 5)
    if recommends and named and not counts:
        return Plan(mode='clarify', tool='clarify')
    count = as_int(raw.get('target_count'))
    count = count if count in counts else (counts[0] if len(counts) == 1 else 3)
    sort = as_text(raw.get('sort')) if as_text(raw.get('sort')) in ('remaining', 'title') else query_sort(message)
    if sort == 'remaining' and not re.search(r'剩餘|最多|most|remaining', message, re.I):
        sort = 'code'
    elif sort == 'title' and not re.search(r'課名|名稱|title|name', message, re.I):
        sort = 'code'
    keyword, section_no = course_filter(keyword, message) if tool in ('courses', 'eligibility') else (keyword, None)
    return Plan(mode=MODE_BY_TOOL[tool], tool=tool, keyword=keyword, section_no=section_no, department=department,
                topic_code=topic_filter(message) if tool == 'courses' else None, school_code=school,
                weekday=weekday, has_seats=bool(OPEN_SEATS.search(message) or (
                    raw.get('has_seats') is True and SEATS.search(message))), sort=sort,
                topic=topic, track_code=track,
                target_count=count,
                available_times=available_times)


# 組合送給 Llama 的系統提示詞（附上 16 種研究方向清單與目前選定的方向）。
def planner_prompt(state):
    context = {'selected_track_code': state.get('track_code'),
               'tracks': {code: track.title for code, track in TRACKS.items()}}
    return PLANNER_PROMPT + '\nContext: ' + json.dumps(context, ensure_ascii=False)


# 呼叫本機 Llama，取得 JSON 格式的查詢計畫（測試會替換這個函式）。
async def request_plan(message, *, system_instruction, meta):
    """Ask the local model for a plan proposal (a JSON object). Tests replace this seam."""
    return await llama.chat_json(system_instruction, message, PLAN_SCHEMA, meta=meta, max_tokens=320,
                                 purpose='course_plan')


# LangGraph 節點 1「intent」：決定這句話要做什麼。順序：固定句型 → 測試替身 → Llama（再經 ground_plan 核對）。
async def classify(state):
    if 'plan' in state:
        return {'plan': state['plan'], 'llm': {'local_rules': True}}
    if settings.chat_stub:
        return {'plan': stub_plan(state['message']), 'llm': {'stub': True}}
    # End all lookup transactions before waiting for the model. Only the masked question and
    # public track names leave the application, and only to the configured local model server.
    with SessionLocal() as lookup:
        clean = redact(lookup, state['user'], state['message'], state.get('language', 'zh'))
    evidence = {}
    raw = await request_plan(clean, system_instruction=planner_prompt(state), meta=evidence)
    plan = ground_plan(raw, state['message'], selected_track=state.get('track_code'))
    controls = {'tool', 'weekday', 'has_seats', 'sort', 'limit', 'target_count', 'available_times',
                'availability_unclear', 'school_code', 'topic_code', 'track_code'}
    trace = plan.model_dump(mode='json', include=controls, exclude_defaults=True)
    return {'plan': plan, 'llm': {**evidence, 'output': trace}}


# 回覆附帶的追蹤資訊：誰規劃的、最後執行了哪個工具、模型伺服器回報的 token 數與耗時。
def agent_trace(state, tools, plan):
    """What planned the answer, the tool that finally ran, and the model server's own evidence."""
    llm = state.get('llm') or {'local_rules': True}
    model = 'local rules' if llm.get('local_rules') else registration_agent.model_label()
    step = 'rules.plan_query' if llm.get('local_rules') else 'stub.plan_query' if llm.get('stub') else 'llama.plan_query'
    return {'graph': GRAPH_NAME, 'model': model, 'intent': plan.tool, 'tools': [step, *tools], 'llm': llm}


# 唯讀工具：依計畫用參數化 SQL 查詢公開課程 View（不會讓模型寫 SQL）。
def query_public_courses(db, term_id, plan):
    school = school_code(plan.school_code)
    department_ids = None
    if plan.department or plan.department_id:
        departments = recommendation.find_departments(db, plan.department, plan.department_id, school=school, term_id=term_id)
        department_ids = [department.id for department in departments]
        if not department_ids:
            return []
    sort = {'code': 'c.code, c.section_no, c.section_id', 'title': 'c.title, c.section_id',
            'remaining': 'c.remaining DESC, c.code, c.section_id'}[plan.sort]
    keyword, section_no = registration_agent.catalog_target(db, term_id, plan.keyword, plan.section_no)
    keyword = recommendation.normalize_keyword(keyword) if keyword else None
    alias_ids = list(db.scalars(select(CourseAlias.course_id).where(
        CourseAlias.normalized_alias.contains(normalize_name(keyword), autoescape=True)).distinct())) if keyword else []
    sql = '''SELECT c.* FROM v_public_section_catalog c
             CROSS JOIN LATERAL (
                 SELECT trim(regexp_replace(lower(normalize(c.section_no, NFKC)), '[[:space:]]+', ' ', 'g')) AS label
             ) section_name
             WHERE c.term_id = CAST(:term_id AS uuid)
             AND (CAST(:keyword AS text) IS NULL OR strpos(lower(c.code), :keyword)>0
                  OR strpos(lower(c.title), :keyword)>0 OR c.course_id=ANY(CAST(:alias_ids AS uuid[])))
             AND (CAST(:school AS text) IS NULL OR c.school_code=:school)
             AND (CAST(:departments AS uuid[]) IS NULL OR c.department_id=ANY(CAST(:departments AS uuid[])))
             AND (CAST(:section_no AS text) IS NULL OR section_name.label=:section_no
                  OR (section_name.label ~ '^[0-9]+$' AND ltrim(section_name.label, '0')=ltrim(:section_no, '0')))
             AND (CAST(:topic AS text) IS NULL OR EXISTS (SELECT 1 FROM v_public_section_topics t
                         WHERE t.section_id=c.section_id AND t.topic_code=:topic))
             AND (CAST(:weekday AS integer) IS NULL OR EXISTS (SELECT 1 FROM v_public_section_meetings m
                        WHERE m.section_id=c.section_id AND m.weekday=:weekday))
             AND (NOT :has_seats OR (c.is_selectable AND c.remaining>0))
             ORDER BY ''' + sort + ' LIMIT :limit'
    with public_engine().connect() as connection:
        return [dict(row) for row in connection.execute(text(sql), {'term_id': term_id,
                'keyword': keyword or None, 'alias_ids': alias_ids,
                'departments': department_ids, 'school': school, 'topic': plan.topic_code,
                'section_no': normalize_section_no(section_no) if section_no else None,
                'weekday': plan.weekday, 'has_seats': plan.has_seats, 'limit': plan.limit}).mappings()]


# LangGraph 節點 2「read_tools」：依計畫執行對應工具（查課、課表、資格查詢、推薦試排、研究路徑…），組成回覆。
def execute(state):
    db, user, plan = state['db'], state['user'], state['plan']
    english = state.get('language') == 'en'
    language = 'en' if english else 'zh'

    def localized(zh, en):
        return en if english else zh

    def course_source(term_id=None, section_id=None, title=None):
        return source(term_id, section_id, title or localized('課程查詢', 'Course search'))

    tid = state['term_id'] or plan.term_id
    if tid:
        try:
            tid = str(UUID(tid))
        except ValueError:
            tid = None
    tools = []
    mode = plan.mode
    sources = []
    answer = ''
    count = 0
    preview = None
    registration = None
    # Local privacy/action guards cannot be overridden by a model's query plan.
    if (re.search('他人|別人|其他同學|student\\d', state['message'], re.I)
            or (english and registration_agent.THIRD_PARTY.search(state['message']))):
        plan = Plan(mode='student_query', tool='privacy')
    elif (re.search('幫我.*(退選|取消登記)|替我.*(退選|取消登記)', state['message'])
          or (plan.tool != 'recommend' and re.search('幫我.*(加選|登記)|替我.*加選', state['message']))):
        plan = Plan(mode='student_query', tool='action')
    track_code = state.get('track_code')
    if track_code and plan.tool not in ('recommend', 'clarify', 'action', 'privacy'):
        plan = plan.model_copy(update={'mode': 'recommendation', 'tool': 'recommend'})
    if plan.tool != state['plan'].tool:
        # Record when a local guard or the selected research track replaced the model's choice.
        tools.append(('track.' if plan.tool == 'recommend' else 'guard.') + plan.tool)
    if not track_code and plan.tool == 'recommend':
        track_code = plan.track_code if plan.track_code in TRACKS else recommendation.topic_code(plan.topic or '')
    has_research_subject = bool(track_code or (plan.topic or '').strip() or any(word.strip() for word in plan.additional_keywords))
    if plan.tool == 'privacy':
        answer = localized('我只能查詢目前登入者本人的資料，無法提供其他學生的課表或選課結果。',
                           "I can only act on your own registration and cannot show another student's data.")
        sources = [source(title=localized('我的課表', 'My timetable'), url='/timetable')]
        mode = 'student_query'
    elif plan.tool == 'action':
        answer = localized('助理可以直接處理明確的單門指令：加選請輸入「我要加選 課名或課號」，'
                           '退選或取消初選登記請輸入「我要退選 課名或課號」或「幫我取消登記 課名」。也可以到我的課表或我的選課操作。',
                           registration_agent.HELP_TEXT)
        sources = [course_source(tid), source(tid, title=localized('我的課表', 'My timetable'),
                                              url='/timetable' + ('?' + urlencode({'term': tid}) if tid else ''))]
        mode = 'student_query'
    elif plan.tool == 'clarify' or plan.mode == 'clarify' or (
            plan.tool == 'recommend' and not (has_research_subject or plan.department or plan.department_id)):
        if plan.availability_unclear:
            answer = localized('請再確認可上課的星期與起訖時間，例如「週四 13:00 至 17:00」。',
                               'Please specify an available day and time range, for example Thursday 13:00 to 17:00.')
        else:
            answer = localized('請告訴我想找的系所、研究主題或課程關鍵字。你也可以指定 1–5 門和可上課時間。',
                               'Tell me the department, research topic, or course keyword. You can also specify 1–5 courses and when you are available.')
        mode, sources = 'clarify', [course_source(tid)]
    elif plan.tool in ('rules', 'greeting'):
        greeting = localized('你好！我可以幫你查課程、課表、選課條件與選課規則。\n', 'Hello! I can help with your courses and registration.\n')
        answer = (greeting if plan.tool == 'greeting' else '') + localized(RULES, registration_agent.RULES_TEXT)
        sources = [source(title=localized(f'選課規則 {RULES_VERSION}', 'Registration rules'), url='/rules')]
        mode = 'simple_chat'
    elif not tid and not (plan.tool == 'recommend' and track_code):
        answer, mode = localized('請先在畫面選擇要查詢的學期。', 'Please choose a term first.'), 'clarify'
        sources = [course_source()]
    elif plan.tool == 'recommend':
        school = roadmap.mentioned_school(state['message']) or school_code(plan.school_code)
        departments = [] if has_research_subject else recommendation.find_departments(
            db, plan.department, plan.department_id, school=school, term_id=tid,
        )
        if len(departments) > 1 and not school and re.match(r"我是|I (?:am|study)|I'm", state['message'].strip(), re.I):
            campus = db.scalar(select(Department.school_id).join(Student, Student.department_id == Department.id)
                               .where(Student.id == user['student_id']))
            departments = [entry for entry in departments if entry.school_id == campus] or departments
        department = departments[0] if len(departments) == 1 else None
        if department is None and not has_research_subject:
            answer = (localized('找到多個同名系所。請一併指定學校。', 'Several departments match. Please specify the university.')
                      if departments else localized('找不到這個系所。請提供完整系所名稱、研究主題或課程關鍵字。',
                                                    'No department matches. Please give its full name, a research topic, or a course keyword.'))
            mode = 'clarify'
            sources = [course_source(tid)]
        else:
            if track_code:
                tid = state['term_id']
            create_draft = not track_code or roadmap.wants_plan(state['message'])
            preview = recommendation.build_selection_plan(
                public_engine(), user['student_id'], tid, plan.topic or '', plan.additional_keywords,
                plan.target_count, plan.available_times, department=department, has_seats=plan.has_seats,
                school=school, track_code=track_code, create_draft=create_draft, language=language,
            )
            mode, count = 'recommendation', len(preview['candidates'])
            tools.extend(('search_department_sections' if department is not None else 'search_related_sections',
                          'build_selection_plan'))
            sources = [course_source(tid, c['section_id'], f'{c["course_code"]} '
                                     f'{i18n.course_title(c["course_code"], c["course_title"], language)} {c["section_no"]}')
                       for c in preview['candidates']] or [course_source(tid)]
            if track_code and not create_draft:
                next_sections = set(preview['roadmap'].get('next_section_ids', ()))
                next_courses = localized('、', ', ').join(
                    i18n.course_title(c['course_code'], c['course_title'], language)
                    for c in preview['candidates'] if c['section_id'] in next_sections)
                track_name = i18n.track_title(track_code, TRACKS[track_code].title, language)
                answer = localized(f'{track_name}的基礎、進階及研究專題如下。',
                                   f'Here are the foundation courses, advanced courses, and project for {track_name}.')
                if next_courses:
                    answer += localized(f'這學期可優先考慮 {next_courses}。', f' Consider {next_courses} this term.')
                elif not tid:
                    answer += localized('選擇學期後可檢查實際班別與資格。', ' Choose a term to check sections and eligibility.')
                else:
                    answer += localized('目前沒有符合選課條件的下一步班別，可先依路徑準備。',
                                        ' No eligible next section is available in this term.')
            else:
                answer = (recommendation.describe_plan(preview, english=english) if tid else
                          localized('請先選擇學期，再確認有哪些班可排入課表。', 'Choose a term to see which sections fit.'))
    else:
        term = reg.get_term(db, tid)
        if plan.tool == 'status':
            from zoneinfo import ZoneInfo
            status = registration = reg.registration_status(db, term)
            tools.append('get_registration_status')
            names = (('初選', '加退選') if not english else ('Initial registration', 'Add/drop'))
            phase = i18n.phase_name(status['phase'], language)
            heading = localized(f'{term.code} 目前階段：{phase}。',
                                f'{i18n.term_name(term.code, language)}: current phase is {phase}.')
            zone = ZoneInfo('Asia/Taipei')
            lines = [heading]
            for period in status['periods']:
                name = names[period['kind'] != 'INITIAL']
                start, end = (period[key].astimezone(zone).strftime('%Y/%m/%d %H:%M')
                              for key in ('starts_at', 'ends_at'))
                lines.append(localized(f'{name}：{start} 至 {end}（臺北時間，截止時刻不再受理）',
                                       f'{name}: {start} to {end} (Taipei time; closes at the end time).'))
            answer, sources = '\n'.join(lines), [course_source(tid)]
            mode = 'simple_chat'
        elif plan.tool in ('courses', 'eligibility'):
            rows = [i18n.localize_row(row, language) for row in query_public_courses(db, tid, plan)]
            tools.append('query_public_courses')
            count = len(rows)
            sources = [course_source(tid, r['section_id'], f'{r["code"]} {r["title"]} {r["section_no"]}') for r in rows]
            if not rows:
                answer = localized('查無符合條件的公開班別，請調整搜尋條件。', 'No public sections match those filters.')
                sources = [course_source(tid)]
            elif plan.tool == 'eligibility':
                if len(rows) != 1:
                    mode = 'clarify'
                    answer = localized('找到多個班別，請從下方連結選擇一個班別，再於詳情檢查選課條件。',
                                       'Several sections match. Open a section below to check eligibility.')
                else:
                    result = reg.eligibility(db, user['student_id'], tid, str(rows[0]['section_id']))
                    tools.append('check_my_eligibility')
                    if english:
                        message = ('You are eligible now.' if result['eligible'] else registration_agent.english_error(
                            result['reason_code'], tid, None, result['details'], db)['message'])
                        answer = (f'{rows[0]["code"]} {rows[0]["title"]}: {message} '
                                  f'Phase: {i18n.phase_name(result["phase"], language)}.')
                    else:
                        answer = f'{rows[0]["title"]}：{result["message"]} 查詢階段：{i18n.phase_name(result["phase"], language)}。'
                    mode = 'student_query'
            else:
                heading = localized(f'找到 {len(rows)} 個班別（最多顯示 {plan.limit} 筆）：',
                                    f'Found {len(rows)} sections (showing up to {plan.limit}):')
                lines = []
                for row in rows:
                    seats = f'{row["remaining"]}/{row["capacity"]}'
                    status = (localized('開放選課', 'Open for registration') if row['is_selectable']
                              else localized('未開放', 'Unavailable'))
                    lines.append(f'• {row["code"]} {row["title"]} {row["section_no"]}｜{row["school_name"]} '
                                 f'{row["department_name"]}｜{row["instructor_name"]}｜'
                                 + localized(f'剩餘 {seats} 名', f'{seats} seats left') + f'｜{status}')
                answer = '\n'.join([heading, *lines])
                mode = 'sql_query'
        elif plan.tool == 'timetable':
            data = reg.get_timetable(db, user['student_id'], tid)
            tools.append('get_my_timetable')
            days = named_weekdays(state['message'])
            day = plan.weekday or (next(iter(days)) if len(days) == 1 else None)
            parts, matches = [], []
            for key, heading in (('items', localized('正式課表：', 'Your enrolled courses:')),
                                 ('pending_items', localized('初選待分發：', 'Pending initial registrations:'))):
                lines = []
                for row in data[key]:
                    meetings = [meeting for meeting in row['meetings'] if not day or meeting['weekday'] == day]
                    if day and not meetings:
                        continue
                    times = registration_agent.meeting_text(meetings) if english else '、'.join(
                        f'星期{"一二三四五六日"[m["weekday"] - 1]} {m["start_time"]:%H:%M}-{m["end_time"]:%H:%M}'
                        for m in meetings)
                    # 列出班別，學生才知道選的是哪一班（例如「CS101 程式設計 A 班」）。
                    label = registration_agent.section_label(row, language)
                    lines.append(f'• {label}' + localized(' ', ': ') + (times or localized('上課時間尚未安排', 'Time TBA')))
                    matches.append(row)
                if lines:
                    parts.append(heading + '\n' + '\n'.join(lines))
                elif key == 'items':
                    # 有指定星期時說「沒有符合」，沒指定時直接說本學期沒有正式選課。
                    parts.append(localized('目前沒有符合條件的正式選課。', 'You have no enrolled courses on that day.') if day
                                 else localized('本學期目前沒有正式選課。', 'You have no enrolled courses this term.'))
            parts.append(localized(f'本學期正式選課合計 {data["total_credits"]} 學分，上限 {data["credit_limit"]} 學分。',
                                   f'Registered total: {data["total_credits"]} of {data["credit_limit"]} credits.'))
            answer = '\n'.join(parts)
            count = len(matches)
            sources = [course_source(tid, row['id'], i18n.course_title(row['code'], row['title'], language))
                       for row in matches] + [
                source(tid, title=localized('我的課表', 'My timetable'), url='/timetable?' + urlencode({'term': tid}))]
            mode = 'student_query'
        elif plan.tool == 'applications':
            data = reg.applications(db, user['student_id'], tid)
            tools.append('get_my_application_results')
            count = len(data['items'])
            lines = []
            for row in data['items']:
                reason = (registration_agent.ENGLISH_REASONS.get(row['reason_code'], row['reason']) if english
                          else row['reason'])
                title = i18n.course_title(row['code'], row['title'], language)
                status = APPLICATION_STATUS[language].get(row['status'], row['status'])
                lines.append(f'• {row["code"]} {title} {row["section_no"]}: {status} {reason or ""}'.rstrip())
            answer = ('\n'.join([localized('你的初選紀錄：', 'Your initial registration results:'), *lines]) if lines
                      else localized('本學期尚無初選登記紀錄。', 'You have no initial registration records this term.'))
            sources = [course_source(tid, r['id'], i18n.course_title(r['code'], r['title'], language))
                       for r in data['items']] + [
                source(tid, title=localized('我的選課', 'My course selections'), url='/applications?' + urlencode({'term': tid}))]
            mode = 'student_query'
        elif plan.tool == 'my_selections':
            timetable = reg.get_timetable(db, user['student_id'], tid)
            pending, enrolled = timetable['pending_items'], timetable['items']
            tools.append('get_my_timetable')
            count = len(pending) + len(enrolled)
            answer = '\n\n'.join(f'{heading}:\n' + ('\n'.join(
                f'• {r["code"]} {i18n.course_title(r["code"], r["title"], language)} {r["section_no"]}' for r in rows)
                or localized('目前沒有紀錄。', 'No records yet.'))
                for heading, rows in ((localized('初選待分發', 'Pending initial registrations'), pending),
                                      (localized('正式選課', 'Enrolled courses'), enrolled)))
            sources = [source(tid, title=localized('我的選課', 'My course selections'), url='/applications?' + urlencode({'term': tid})),
                       source(tid, title=localized('我的課表', 'My timetable'), url='/timetable?' + urlencode({'term': tid}))]
            mode = 'student_query'
    as_of = preview['registration']['as_of'] if preview and preview['registration'] else datetime.now(timezone.utc)
    result = {'mode': mode, 'answer': answer, 'sources': sources, 'as_of': as_of.isoformat(), 'language': 'en' if english else 'zh',
              'request_id': state['request_id'], 'agent': agent_trace(state, tools, plan)}
    if preview is not None:
        result['recommendation'] = preview
    if registration is not None:
        result['registration'] = registration
    return {'result': result, 'tools': tools, 'count': count}


# 建立中文助理的 LangGraph：START → intent（classify）→ read_tools（execute）→ END
builder = StateGraph(State)
builder.add_node('intent', classify)
builder.add_node('read_tools', execute)
builder.add_edge(START, 'intent')
builder.add_edge('intent', 'read_tools')
builder.add_edge('read_tools', END)
graph = builder.compile()


# 明確選課指令走交易工具；中英文查詢、推薦與試排共用下方的查詢流程。
async def handle_chat(db, user, message, term_id, request_id, *, request_key=None, digest=None,
                      channel='CHAT_TEXT', selected_section=None, choice_key=None, track_context=None, deadline=None):
    message = message.strip()
    if not message:
        raise DomainError(422, 'EMPTY_MESSAGE', '請輸入選課問題。')
    term_id = resolve_term_id(term_id)
    language = i18n.language_of(message)
    english = language == 'en'
    if digest is None and request_key:
        digest = fingerprint(term_id, channel, message.encode('utf-8'), selected_section, choice_key)
        replay = await run_in_threadpool(existing_response, user, term_id, request_key, digest)
        if replay is not None:
            return replay
    if selected_section or choice_key:
        if not (selected_section and choice_key and term_id):
            raise DomainError(409, 'CHAT_CHOICE_INVALID', registration_agent.say(language, 'choice_invalid'),
                              {'language': language})
        return await registration_agent.handle(user, message, term_id, request_id, request_key=request_key,
                                               digest=digest, selected_section=selected_section, choice_key=choice_key,
                                               channel=channel, deadline=deadline, language=language)
    query_tool = english_query_tool(message) if english else None
    tracks = roadmap.identify_tracks(message) if not query_tool or query_tool == 'recommend' else []
    continuation = track_context in TRACKS and roadmap.wants_plan(message)
    # 中文提到其他同學的訊息先由隱私防護回覆，不送給模型；英文由選課 Agent 自己把關。
    privacy = bool(re.search(r'他人|別人|其他同學|student\d', message, re.I)
                   or (english and registration_agent.THIRD_PARTY.search(message)))
    command = None if english or privacy else parse_command(message)
    # Teacher specification: add/drop in natural language through LangGraph and Llama 3.2 3B. Chinese
    # and English use the same agent; a complete Chinese command is read by local rules, so it also
    # works when no model is configured.
    if not continuation and (
            (english and not query_tool and registration_agent.handles(message, lambda _: tracks))
            or (not english and not privacy and (
                (command is not None and (command.target or command.choose_own or not registration_agent.model_ready()))
                or (registration_agent.model_ready() and registration_agent.handles(message, lambda _: tracks, 'zh'))))):
        return await registration_agent.handle(user, message, term_id, request_id, request_key=request_key,
                                               digest=digest, channel=channel,
                                               deadline=deadline, language=language, command=command)

    plan = Plan(mode='student_query', tool='privacy') if privacy else local_plan(message) if not english else None
    if plan is not None or re.search(r'^(?:請)?(?:查詢|查|列出)|剩餘名額|能加選|可加選', message):
        tracks = []
    if not tracks and continuation and not privacy:
        tracks = [track_context]
    if len(tracks) > 1:
        return {'mode': 'clarify', 'language': language,
                'answer': 'Choose one research direction to see its study path.' if english
                else '請選擇一個研究方向，我會依方向提供修課路徑。',
                'track_choices': [{'track_code': code, 'title': i18n.track_title(code, TRACKS[code].title, language)}
                                  for code in tracks],
                'sources': [source(term_id, title=i18n.pick(language, '課程查詢', 'Course search'))],
                'request_id': request_id, 'as_of': datetime.now(timezone.utc)}
    track = tracks[0] if tracks else None
    if track and plan is None and (roadmap.is_quick_plan_request(message)
                                   or settings.chat_stub or not settings.llama_base_url):
        plan = local_roadmap_plan(message, track)
    if plan is None and not english and not track and (roadmap.DIRECTION_REQUEST.search(message) or roadmap.wants_plan(message)) and not re.search(
        r'研究方向(?:是|為|[:：])|推薦.+(?:相關|領域|方向)', message,
    ):
        plan = Plan(mode='clarify', tool='clarify')
    if plan is None and not settings.chat_stub and not settings.llama_base_url:
        log.warning(json.dumps({'request_id': request_id, 'mode': 'unavailable', 'reason_code': 'LLAMA_NOT_CONFIGURED'}))
        raise (registration_agent.unavailable(term_id, 'LLAMA_NOT_CONFIGURED', 'en') if english
               else unavailable(term_id, 'LLAMA_NOT_CONFIGURED'))
    begin = time.monotonic()
    state: State = {'db': db, 'user': user, 'message': message, 'term_id': term_id, 'request_id': request_id,
                    'track_code': track, 'language': language}
    if plan is not None:
        state['plan'] = plan
    try:
        # The local model may need to load into memory on its first request.
        result = await asyncio.wait_for(graph.ainvoke(state), timeout=settings.llama_timeout_seconds + 5)
        agent = result['result']['agent']
        # Log tool names and model server metrics. Keep the plan itself out of logs.
        log.info(json.dumps({'request_id': request_id, 'graph': GRAPH_NAME, 'model': agent['model'],
                             'mode': result['result']['mode'], 'intent': agent['intent'], 'tools': agent['tools'],
                             'llm': {key: value for key, value in agent['llm'].items() if key != 'output'},
                             'elapsed_ms': round((time.monotonic()-begin)*1000),
                             'result_count': result.get('count', 0)}, ensure_ascii=False, default=str))
        return result['result']
    except DomainError:
        raise
    except Exception as error:
        reason_code = failure_reason(error)
        log.warning(json.dumps({'request_id': request_id, 'graph': GRAPH_NAME, 'mode': 'unavailable',
                                'reason_code': reason_code, 'error_class': type(error).__name__}))
        raise (registration_agent.unavailable(term_id, reason_code, 'en') if english
               else unavailable(term_id, reason_code)) from None
