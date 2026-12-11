"""LangGraph registration agent for Chinese and English (FR-21, FR-22; teacher items T-01, T-09, T-10, T-11).

Graph: understand -> decide -> registration_tool | read_tool | reply -> END

* ``understand`` asks Llama 3.2 3B for a structured intent (JSON schema). The model never
  writes SQL, never chooses the student, and never sees database rows. A complete Chinese
  command such as 「我要加選 CS101 A 班」 is read by local rules instead, so it also works
  without a model.
* ``decide`` applies deterministic guards to the original sentence. A write needs an add/drop
  intent, an explicit first-person request, and no negation, condition, quotation, third party
  or second course. Anything else becomes a read-only answer or a clarification.
* ``registration_tool`` resolves exactly one section in the backend and calls the same
  transaction service as the web (`registration.add_enrollment` / `drop_enrollment`).
* ``read_tool`` uses designated read tools: eligibility, the student's own timetable,
  registration status and a parameterised public-catalog query.

Both languages go through the same nodes and tools; only the sentence patterns, the model
prompt and the reply text differ (``state['language']``).
"""
# 【檔案用途】選課 Agent：用中文或英文自然語言加選、退選、查資格、查課表（兩種語言功能相同）。
# 【對應老師需求】T-01 英文自然語言加退選、T-09 LangGraph、T-10 Llama 3.2 3B、T-11 Agent 只能經指定工具存取資料庫
# 【LangGraph 流程】understand（Llama 解析意圖）→ decide（規則把關）→ registration_tool / read_tool / reply → END
# 【安全設計】模型不寫 SQL、不選學生、看不到資料庫內容；真正寫入由 registration.add_enrollment / drop_enrollment 完成。
# 【呼叫者】agent/chat.py 的 handle_chat()（英文或中文的加退選請求）

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal, TypedDict
from unicodedata import normalize
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi.encoders import jsonable_encoder
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from ..llm import llama
from ..services import registration as reg
from ..core.catalog_data import department_names, normalize_name, school_prefix
from .chat_enrollment import fingerprint, normalize_section_no, record_chat, replay_chat, transcript_digest
from .chat_sources import source
from .privacy import INTENT_TRACE_FIELDS, redact
from . import i18n, roadmap
from .i18n import CJK, is_english  # noqa: F401  (is_english is re-exported for callers)
from ..core.config import settings
from ..core.db import SessionLocal, public_engine
from ..core.errors import DomainError
from ..core.models import Application, Course, CourseAlias, Department, Enrollment, IdempotencyKey, School, Section

log = logging.getLogger('courses.agent.registration')
GRAPH_NAME = 'registration_agent'
TAIPEI = ZoneInfo('Asia/Taipei')
WRITE_INTENTS = ('add_course', 'drop_course')
PHASE_ACTIONS = {'INITIAL': {'add_course': 'apply', 'drop_course': 'cancel'},
                 'ADD_DROP': {'add_course': 'add', 'drop_course': 'drop'}}
READ_INTENTS = ('check_eligibility', 'my_timetable', 'search_courses', 'registration_status')
INTENTS = (*WRITE_INTENTS, *READ_INTENTS, 'rules', 'greeting', 'unsupported')
# Names kept for callers that only need the English texts.
ENGLISH_REASONS = i18n.REASONS['en']
RULES_TEXT = i18n.RULES_TEXT['en']
HELP_TEXT = i18n.HELP_TEXT['en']

# ---- deterministic language signals: English ----------------------------------------------------
CODE_STEM = r'[A-Za-z]{2,6}(?:-[A-Za-z]{2,6})*-?\d{3}'
COURSE_CODE = re.compile(rf'\b({CODE_STEM}[A-Za-z]?)\b')
# A label can contain multiple words. Stop at a clause boundary or a known request suffix.
SECTION_CONTEXT = (r'at\s+(?:ntu(?:st)?|ntnu|national\s+taiwan)\b|'
                   r'(?:for\s+)?(?:this|the\s+current)\s+(?:term|semester)\b')
LABEL_END = (rf'(?=$|[。！？、；，]|[,.!?;:](?=\s*(?:$|{SECTION_CONTEXT}|(?:section|sec|class|group|i|my|please|if|unless|'
             r'and|or|plus|as\s+well\s+as|thanks|email|phone|password)\b))|\s+(?:please|pls|now|asap|thanks|thank\s+you|for\s+me|'
             rf'again|right\s+away|if|unless|only\s+(?:on|if|when)|from\s+my|in\s+(?:initial|my)|during\s+|registration|application)\b|'
             rf'\s+(?:{SECTION_CONTEXT}))')
SECTION_TOKEN = re.compile(r'\b(?P<marker>section|sec|class|group)\b[.:]?\s*'
                           rf'(?:(?:no|number)\b[.:]?\s*|#\s*)?(?P<label>.+?){LABEL_END}', re.I)
CODE_SECTION = re.compile(rf'(?<![A-Za-z0-9]){CODE_STEM}(?:\s*[,-]\s*|\s+)'
                          rf'([A-Za-z0-9_].*?){LABEL_END}', re.I)
SECTION_SENTENCE_PUNCTUATION = ',.!?;:，。！？；：、'
NOT_A_SECTION = {'OF', 'FOR', 'IN', 'ON', 'AT', 'TO', 'IS', 'THE', 'THAT', 'THIS', 'WITH', 'FROM', 'AND', 'OR',
                 'PLEASE', 'PLS', 'NOW', 'IF', 'BUT', 'AS', 'BY', 'WHICH', 'THERE', 'TOO', 'ALSO', 'NUMBER', 'NO',
                 'ASAP', 'THANKS', 'COURSE', 'CLASS', 'REGISTRATION', 'APPLICATION', 'AGAIN'}
# Initial registration named explicitly: such a request never changes the add/drop timetable.
INITIAL_WORDS = re.compile(
    r'\b(?:initial|pre-?registration|pending\s+(?:registration|application)s?|'
    r'cancel|withdraw\b[^.!?;]*\b(?:registration|application))\b', re.I)
EXPLICIT = re.compile(
    r"^(?:(?:hi|hello|hey|ok(?:ay)?)[\s,!.]+)?(?:please[\s,]+)?(?:"
    r"(?:enroll|register|sign)\s+me\b|(?:add|drop|remove|cancel|withdraw\s+(?:me\s+from|my|the)|unenroll\s+me\s+from|unregister\s+me\s+from|"
    r"take\s+me\s+out\s+of|put\s+me\s+in(?:to)?|get\s+me\s+(?:into|out\s+of))\b|"
    r"i(?:'d|\s+would)\s+like\s+to\s+(?:enroll|register|add|take|join|drop|remove|cancel|withdraw|unenroll|sign\s+up)|"
    r"i\s+(?:want|need|wish)\s+to\s+(?:enroll|register|add|take|join|drop|remove|cancel|withdraw|unenroll|sign\s+up)|"
    r"(?:can|could|would|will)\s+(?:you|u)\s+(?:please\s+|pls\s+)?(?:enroll|register|add|sign|put|get|drop|remove|cancel|withdraw|unenroll|"
    r"take\s+me\s+out))",
    re.I)
NEGATION = re.compile(r"\b(?:don'?t|do\s+not|doesn'?t|never|no\s+need|not|cancel\s+that|never\s*mind|stop)\b", re.I)
QUESTION = re.compile(r'^\s*(?:(?:can|could|may|might|should|would)\s+i|am\s+i|is\s+it\s+possible|is\s+there|'
                      r'do\s+i|will\s+i|are\s+there)\b', re.I)
# A standalone courtesy such as "if possible" can precede the request or end the sentence.
COURTESY = r"if\s+(?:possible|you\s+(?:can|could)|that(?:['’]s|\s+is)\s+(?:ok|okay|alright))"
POLITE_IF = re.compile(rf"^\s*{COURTESY}\s*,\s*|\b{COURTESY}(?=\s*[.!?]*$)", re.I)
CONDITIONAL = re.compile(r'\b(?:if|unless|in\s+case|when(?:ever)?|once|until|provided(?:\s+that)?|as\s+long\s+as|'
                         r'only\s+(?:when|on|after|before|with|for)|subject\s+to|depending\s+on|instead\s+of|rather\s+than|'
                         r'(?:after|before)\s+(?:i|we|you|my|our)\b)\b', re.I)
SCHEDULE_QUALIFIER = re.compile(r'\b(?:mon(?:day)?|tue(?:sday)?|wed(?:nesday)?|thu(?:rs(?:day)?)?|fri(?:day)?|'
                                r'sat(?:urday)?|sun(?:day)?)s?\b|(?:星期|禮拜|[週周])[一二三四五六日天]|'
                                r'(?<![-\w])(?:mornings?|afternoons?|evenings?|nights?)\b(?![-_](?!only\b)[a-z0-9])|'
                                r'\b(?:weekdays?|weekends?|noon|midnight|tomorrow|tonight|'
                                r'next\s+(?:week|month|term|semester)|later\s+today)\b|'
                                r'\b\d{1,2}(?::\d{2}\b|\s*[ap]\.?m\b)|'
                                r'早上|上午|中午|下午|傍晚|晚上|夜間|平日|週末|周末|明天|下[週周]|下(?:個)?學期|'
                                r'\d{1,2}\s*[點时時](?!數)', re.I)
TIME_GREETING = re.compile(r'^\s*(?:good (?:morning|afternoon|evening)|早安|午安|晚安)[\s,.!，。！]+', re.I)
SECTION_DAYPART = re.compile(r'(?:\b(?:section|sec)\b[.:]?\s*(?:(?:no|number)\b[.:]?\s*|#\s*)?|班(?:號|別)\s*:?\s*)'
                             r'(?:(?:mornings?|afternoons?|evenings?|nights?)\b(?![-\s]+only\b)|'
                             r'早上|上午|中午|下午|傍晚|晚上|夜間)', re.I)
QUOTED = re.compile(r'["“”«»]|\b(?:said|says|told\s+me|asked\s+me)\b', re.I)
THIRD_PARTY = re.compile(
    r"\bmy\s+(?:friend|classmate|roommate|brother|sister|partner|girlfriend|boyfriend|son|daughter|teammate)s?\b|"
    r"\bon\s+behalf\s+of\b|\bfor\s+(?:him|her|them|someone(?:\s+else)?|another\s+student|other\s+students?)\b|"
    r"\b(?:enroll|register|sign|drop|remove|withdraw|put|add)\s+(?:him|her|them|someone)\b|"
    r"\b(?:his|her|their|(?!(?:today|tomorrow|tonight|week|term|semester|year|monday|tuesday|wednesday|thursday|"
    r"friday|saturday|sunday)'s)\w+'s)\s+(?:schedule|timetable|courses?|classes|registration|grades?)\b|"
    r"\bstudent\s*\d{1,3}\b|\b[bB]\d{7,}\b|\bother\s+(?:student|people)'?s?\b", re.I)
SECOND_ACTION = re.compile(r'\b(?:and|&|plus|then|also)\s+(?:also\s+)?(?:add|drop|enroll|remove|register|take)\b', re.I)
# 「全部的課」"all my courses" 也是多門課：一次只處理一門，請學生分開送出。
ALL_COURSES = re.compile(r'\b(?:all|every|each)\s+(?:of\s+)?(?:my\s+|the\s+|these\s+|those\s+)?'
                         r'(?:courses?|classes|class|sections?|registrations?)\b|\beverything\b|'
                         r'(?:所有|全部)(?:的)?(?:課|班|登記|選課)|全部(?:都)?(?:退|加|取消)|(?:都|全)退掉', re.I)
VAGUE = {'', 'it', 'this', 'that', 'course', 'thecourse', 'thiscourse', 'thatcourse', 'class', 'theclass',
         'thisclass', 'thatclass', 'one', 'thatone', 'thisone', 'something', 'acourse', 'mycourse', 'courses',
         'allcourses', 'everything', 'all',
         # Chinese words that do not name a course.
         '課', '課程', '這門課', '這門', '那門課', '那門', '這堂課', '那堂課', '這個', '那個', '它', '該課',
         '一門課', '我的課', '我的課程', '所有課', '全部', '全部的課', '這班', '那班', '嗎', '呢'}

REGISTRATION_WORDS = re.compile(
    r'\b(?:enroll|register|add|drop|remove|withdraw|unenroll|sign\s+me|put\s+me|take|join|timetable|schedule|'
    r'credits?|seats?|sections?|courses?|classes|deadline|prerequisites?|eligib\w*|rules?|hi|hello|hey|thanks?)\b', re.I)
# Verbs that change a timetable, and words that ask for study advice.
WRITE_VERBS = re.compile(
    r'\b(?:enroll|register|add|drop|remove|cancel|withdraw|unenroll|sign\s+me|put\s+me|get\s+me\s+(?:into|out))\b', re.I)
EN_ACTION = re.compile(r'\b(?P<drop_course>drop|remove|cancel|withdraw|unenroll|unregister|take\s+me\s+out|'
                       r'get\s+me\s+out)\b|\b(?P<add_course>add|enroll|register|sign\s+(?:me\s+)?up|'
                       r'take|join|put\s+me\s+in(?:to)?|get\s+me\s+into)\b', re.I)
ADVICE_WORDS = re.compile(
    r'\b(?:research|topic|direction|path|roadmap|study|studying|interested|interest|recommend\w*|suggest\w*|advice|'
    r'plan|focus|field|career|learn\w*)\b', re.I)

# ---- deterministic language signals: Chinese ----------------------------------------------------
# 中文沒有空格，課號前後不能用 \b 判斷，改用「前後不是英數字」。
ZH_CODE = re.compile(rf'(?<![A-Za-z0-9])({CODE_STEM}[A-Za-z]?)(?![A-Za-z0-9])')
# 「班號 A-2」和「A-2 班」都保留完整班號。「CS101班」仍是課號。
ZH_SECTION_TOKEN = re.compile(rf'班(?:別|號)\s*[:：]?\s*(?P<label>.+?)'
                              rf'(?:{LABEL_END}|(?=\s*(?:的(?:初選)?登記|嗎|呢)\s*[。.!?？]*$))|'
                              rf'(?P<course>(?<![A-Za-z0-9]){CODE_STEM}[A-Za-z]?)(?![A-Za-z0-9])\s*(?:第\s*)?(?!第\s*[A-Za-z0-9])'
                              r'(?P<qualified_suffix>[\u3400-\u9fff][\u3400-\u9fffA-Za-z0-9_./ -]{0,31}?)\s*班(?![級號別])|'
                              r'(?:第\s*)?(?P<suffix>(?<![A-Za-z0-9_./-])[A-Za-z0-9_./-]+'
                              r'(?:\s+[A-Za-z0-9_./-]+)*|[甲乙丙丁戊己庚辛壬癸零一二三四五六七八九十]+)'
                              r'\s*班(?![級號別])')
UNPARSED_ZH_SECTION = re.compile(r'[\u3400-\u9fff](?<!碩士|博士|學士|專業|在職)班(?![級號別])')
# 明確提到初選（或「登記」，本系統的初選用語）：只走初選登記，不會變動加退選的正式課表。
ZH_INITIAL = re.compile(r'初選|登記|取消(?!選課)')
# 會改變課表的動詞：加選、退選、登記、取消登記…（「修」只在「我要修／我想修／我可以修」這類說法後面才算）。
ZH_WRITE = (r'(?:加選|退選|退掉|退課|登記|報名|選修|取消(?:初選)?(?:登記|選課)?|加入|加進|加到|放進|排進|'
            r'(?:(?<=[要想請我能])|(?<=可以))修(?!過|改))')
ZH_WRITE_VERBS = re.compile(ZH_WRITE)
# 明確請求：我要／我想／請／幫我… 後面緊接動詞（可夾「把 某課」），或句首就是動詞（「退選 CS101 A 班」）。
ZH_EXPLICIT = re.compile(
    r'(?:^|[，,。！!\s])\s*(?:(?:請|麻煩|拜託|可以|能不能|可不可以|可否|能否)\s*(?:你\s*)?)?'
    r'(?:我\s*(?:要|想要|想|需要)|幫我|替我|請)\s*(?:幫我|替我)?\s*(?:把[^，,。！!?？]{1,40}?)?' + ZH_WRITE
    + r'|^\s*(?:把[^，,。！!?？]{1,40}?)?' + ZH_WRITE)
# 客氣的請求（可以幫我…嗎）不是問句；「我可以…嗎」才是問資格。
ZH_POLITE_REQUEST = re.compile(r'(?:可以|能|能不能|可不可以|可否|能否|麻煩|請)\s*(?:你\s*)?[幫替]我')
ZH_FIRST_PERSON_ABILITY = re.compile(r'我\s*(?:現在|目前|這學期|還)?\s*'
                                     r'(?:可以|能不能|可不可以|能|有沒有辦法|是否(?:可以|能)|可否|能否)')
ZH_ABILITY_QUESTION = re.compile(ZH_FIRST_PERSON_ABILITY.pattern + r'|是否|能不能|可不可以|會不會|要不要')
ZH_QUESTION_END = re.compile(r'(?:嗎|呢|吧)\s*[?？。！!]*\s*$|[?？]\s*$')
ZH_NEGATION = re.compile(r'不要|不用|不想|不必|不需要|不打算|先別|別(?=[幫替加退選登取動再])|甭|免了|算了|先不|沒有要')
ZH_POLITE_IF = re.compile(r'(?:如果|若|要是)?\s*(?:可以|方便|可能)的話')
ZH_CONDITIONAL = re.compile(r'如果|假如|要是|若|倘若|萬一|只要|除非|一旦|的話|才(?:幫我|加選|退選)|'
                            r'(?:僅|只)(?:限|在|選|排)|限[^，。!?！？]{0,18}(?:授課|開課|上課)|等[^，。!?！？]{0,24}再|'
                            r'後\s*(?:再|才)\s*(?:幫我)?(?:加選|退選|登記)')
ZH_ACTION = re.compile(r'(?P<drop_course>退選|退掉|退課|取消(?:初選)?(?:登記|選課)?)|'
                       r'(?P<add_course>加選|(?<!的)初選登記|(?<!的)(?<!初選)登記|報名|選修|加入|加進|加到|放進|排進|'
                       r'(?:(?<=[要想請我能])|(?<=可以))修(?!過|改))')
ZH_QUOTE = re.compile(r'[「『“"]([^」』”"]*)[」』”"]?')
ZH_REPORTED = re.compile(r'(?:說|講|告訴我|叫我|要我)\s*[：:，,]?\s*[「『“"]')
ZH_THIRD_PARTY = re.compile(
    r'朋友|(?<!本)同學(?!期)|室友|學長|學姐|學姊|學弟|學妹|男友|女友|男朋友|女朋友|哥哥|姊姊|姐姐|弟弟|妹妹|'
    r'爸爸|媽媽|兒子|女兒|同事|組員|隊友|他人|別人|其他(?:同學|人|學生)|[幫替給]\s*(?:他|她)|'
    r'(?:他|她)(?:們)?的(?:課表|課|選課|成績|登記)|student\s*\d{1,3}|(?<![A-Za-z0-9])[Bb]\d{7,}|學號', re.I)
ZH_SECOND_ACTION = re.compile(r'(?:和|跟|及|以及|還有|並且|然後|同時|順便|[，,]\s*再)\s*(?:幫我|請|要|也)?\s*' + ZH_WRITE)
# 研究方向、推薦或試排的請求交給查詢助理，不由選課 Agent 處理。
ZH_ADVICE = re.compile(r'推薦|建議|試排|研究方向|研究主題|修課路徑|路徑|規劃|該修什麼|修什麼|選什麼')
# 問日期、規則、初選結果等資訊（不是要加退選）的句子也交給查詢助理，和英文的查詢句相同。
ZH_QUERY = re.compile(r'結果|紀錄|狀態|截止|什麼時候|何時|規則|日期|期間|有哪些|哪些課|多少')


# 這則訊息要不要交給選課 Agent：英文的加退選或選課問題；中文要「針對自己的加退選」才進來
# （明確請求、否定、我可以…嗎、有課號或引述），一般的規則、日期與推薦問題留給查詢助理。
def handles(message, identify_tracks, language='en'):
    """Registration requests go to this agent. A message that names a research track such as
    "RF" or "Edge AI", alone or with study-advice words and without asking to add or drop,
    keeps using the roadmap flow (FR-20), e.g. "My research topic is Edge AI, 2 courses"."""
    if language == 'zh':
        text_value = normalize('NFKC', message)
        if not ZH_WRITE_VERBS.search(text_value) or ZH_ADVICE.search(text_value) and not ZH_CODE.search(text_value):
            return False
        if ZH_EXPLICIT.search(text_value):
            return True
        if ZH_QUERY.search(text_value):
            return False
        return bool(ZH_NEGATION.search(text_value) or ZH_FIRST_PERSON_ABILITY.search(text_value)
                    or ZH_CODE.search(text_value) or ZH_QUOTE.search(text_value))
    if not is_english(message):
        return False
    if not identify_tracks(message) or WRITE_VERBS.search(message):
        return True
    return not (ADVICE_WORDS.search(message) or not REGISTRATION_WORDS.search(message))


# 用規則從原句抽出的「訊號」：課號、班別、否定、問句、條件句、引述、提到他人、多門課等。
class Signals(BaseModel):
    explicit: bool
    negated: bool
    question: bool
    question_mark: bool
    conditional: bool
    quoted: bool
    third_party: bool
    multiple: bool
    initial: bool = False
    codes: list[str]
    sections: list[str]
    actions: set[str]


def section_labels(message, language):
    """Collect full labels and leave only course-code candidates in the remaining text."""
    labels = []

    def take_label(match):
        groups = match.groupdict()
        raw_label = groups.get('label') or groups.get('qualified_suffix') or groups.get('suffix')
        prefix = groups.get('course') or ''
        if prefix and ZH_CODE.search(raw_label):
            return match.group()
        if groups.get('suffix'):
            course_codes = list(ZH_CODE.finditer(raw_label))
            if len(course_codes) > 1 or (course_codes and course_codes[0].end() == len(raw_label)):
                return match.group()
            if course_codes:
                prefix = raw_label[:course_codes[0].end()]
                raw_label = raw_label[len(prefix):].lstrip()
        label = raw_label.rstrip(SECTION_SENTENCE_PUNCTUATION + ' ')
        if not label or label.upper() in NOT_A_SECTION:
            return match.group()
        # "class CS101" and "CS101班" can name the course itself. After "section" or
        # "班號", a code-shaped label really is a section label.
        if (groups.get('marker', '').lower() in ('class', 'group')
                and ZH_CODE.fullmatch(label.split()[0]) and not ZH_CODE.search(message[:match.start()])):
            return match.group()
        labels.append(label.upper())
        return prefix + ' ' + raw_label[len(label):]

    course_text = SECTION_TOKEN.sub(take_label, message)
    if language == 'zh':
        course_text = ZH_SECTION_TOKEN.sub(take_label, course_text)
    # Unmarked labels can use either case. Request fillers are handled by LABEL_END / NOT_A_SECTION.
    for token in CODE_SECTION.findall(course_text):
        label = token.rstrip(SECTION_SENTENCE_PUNCTUATION + ' ')
        if not label or label.split()[0].upper() in NOT_A_SECTION:
            continue
        labels.append(label.upper())
    return list(dict.fromkeys(labels)), course_text


def has_condition(message):
    message = TIME_GREETING.sub('', POLITE_IF.sub('', ZH_POLITE_IF.sub('', message)))
    # A daypart in the literal section label is not a time filter. Conditions elsewhere still apply.
    return bool(CONDITIONAL.search(message) or ZH_CONDITIONAL.search(message)
                or SCHEDULE_QUALIFIER.search(SECTION_DAYPART.sub(' ', message)))


def action_words(message):
    message = re.sub(r'\badd\s*[/–-]\s*drop\b', '', message, flags=re.I)
    return {match.lastgroup for pattern in (EN_ACTION, ZH_ACTION) for match in pattern.finditer(message)}


# 分析原句，產生 Signals（不靠模型，給 decide 做把關用）。
def analyze(message, language='en'):
    text_value = ' '.join(normalize('NFKC', message).split())
    if language == 'zh':
        return analyze_chinese(text_value)
    sections, course_text = section_labels(text_value, language)
    codes = list(dict.fromkeys(code.upper() for code in COURSE_CODE.findall(course_text)))
    return Signals(
        explicit=bool(EXPLICIT.search(POLITE_IF.sub('', text_value))),
        negated=bool(NEGATION.search(text_value)),
        question=bool(QUESTION.search(text_value)),
        question_mark=text_value.endswith('?'),
        conditional=has_condition(text_value),
        quoted=bool(QUOTED.search(text_value)),
        third_party=bool(THIRD_PARTY.search(text_value)),
        multiple=len(codes) > 1 or bool(SECOND_ACTION.search(text_value) or ALL_COURSES.search(text_value)),
        initial=bool(INITIAL_WORDS.search(text_value) or ZH_INITIAL.search(text_value)),
        codes=codes, sections=sections, actions=action_words(text_value),
    )


# 中文句子的訊號：和英文相同的欄位，用中文的說法判斷。
def analyze_chinese(text_value):
    sections, course_text = section_labels(text_value, 'zh')
    codes = list(dict.fromkeys(code.upper() for code in ZH_CODE.findall(course_text)))
    polite = bool(ZH_POLITE_REQUEST.search(text_value))
    question = bool(ZH_ABILITY_QUESTION.search(text_value) and not polite
                    or ZH_QUESTION_END.search(text_value) and not polite)
    quoted = bool(ZH_REPORTED.search(text_value)) or any(
        ZH_WRITE_VERBS.search(segment) for segment in ZH_QUOTE.findall(text_value))
    return Signals(
        explicit=bool(ZH_EXPLICIT.search(text_value)),
        negated=bool(ZH_NEGATION.search(text_value)),
        question=question, question_mark=False,
        conditional=has_condition(text_value),
        quoted=quoted,
        third_party=bool(ZH_THIRD_PARTY.search(text_value)),
        multiple=len(codes) > 1 or bool(ZH_SECOND_ACTION.search(text_value) or ALL_COURSES.search(text_value)),
        initial=bool(ZH_INITIAL.search(text_value) or INITIAL_WORDS.search(text_value)),
        codes=codes, sections=sections, actions=action_words(text_value),
    )


# Llama 必須回傳的 JSON 結構（意圖、課程、班別、是否明確要求、是否否定…），以 Pydantic 驗證。
# ---- model contract ---------------------------------------------------------------------------
class Intent(BaseModel):
    model_config = ConfigDict(extra='ignore')
    intent: Literal[INTENTS]
    course: str | None = Field(default=None, max_length=80)
    section: str | None = Field(default=None, max_length=32)
    weekday: int | None = Field(default=None, ge=1, le=7)
    has_seats: bool = False
    negated: bool = False
    other_person: bool = False
    explicit_request: bool = False

    # 空字串視為沒填（None）。
    @field_validator('course', 'section', mode='before')
    @classmethod
    def blank_is_none(cls, value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    # 模型回 null 的布林欄位視為 False。
    @field_validator('has_seats', 'negated', 'other_person', 'explicit_request', mode='before')
    @classmethod
    def null_is_false(cls, value):
        return False if value is None else value


INTENT_SCHEMA = {
    'type': 'object',
    'properties': {
        'intent': {'type': 'string', 'enum': list(INTENTS)},
        'course': {'type': ['string', 'null']},
        'section': {'type': ['string', 'null'], 'maxLength': 32},
        'weekday': {'type': ['integer', 'null']},
        'has_seats': {'type': 'boolean'},
        'negated': {'type': 'boolean'},
        'other_person': {'type': 'boolean'},
        'explicit_request': {'type': 'boolean'},
    },
    'required': ['intent', 'course', 'section', 'weekday', 'has_seats', 'negated', 'other_person',
                 'explicit_request'],
}
SYSTEM_PROMPT = """You read ONE message from a university student and extract their course-registration request.
Return only a JSON object with these keys: intent, course, section, weekday, has_seats, negated, other_person,
explicit_request.
Never answer the student, never invent course codes, never output SQL.
intent values:
- add_course: the student asks you to enroll/add/register them in a course now.
- drop_course: the student asks you to drop/remove/withdraw them from a course, or to cancel their registration for a course, now.
- check_eligibility: the student asks whether they can or may take/add a course.
- my_timetable: the student asks about their own schedule, enrolled courses or credits.
- search_courses: the student wants to find or list courses, sections or open seats.
- registration_status: the student asks about registration dates, deadlines or the current phase.
- rules: the student asks about registration rules (credit limit, time conflicts, prerequisites).
- greeting: hello, thanks or small talk.
- unsupported: anything else.
course: the course code (like CS101) or course name exactly as written by the student, else null.
section: the section label (like A, B, 01) only when the student states it, else null.
weekday: 1=Monday ... 7=Sunday when the student names a day, else null.
has_seats: true when the student asks for open seats.
negated: true when the student says NOT to do something (e.g. "don't drop").
other_person: true when the request is for someone other than the student.
explicit_request: true only when the student directly asks you to make an add or drop change now, in any wording
(polite, casual or imperative). false for questions, past events, plans, hypotheticals and anything else.
Examples:
"Please enroll me in CS101, section A." -> {"intent":"add_course","course":"CS101","section":"A","weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":true}
"I'd like to add CS101 A." -> {"intent":"add_course","course":"CS101","section":"A","weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":true}
"Remove CS101 A from my schedule." -> {"intent":"drop_course","course":"CS101","section":"A","weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":true}
"Can I take Data Structures?" -> {"intent":"check_eligibility","course":"Data Structures","section":null,"weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":false}
"Please cancel my registration for EE101 B." -> {"intent":"drop_course","course":"EE101","section":"B","weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":true}
"Don't drop CS101." -> {"intent":"drop_course","course":"CS101","section":null,"weekday":null,"has_seats":false,"negated":true,"other_person":false,"explicit_request":false}
"Which courses on Friday still have seats?" -> {"intent":"search_courses","course":null,"section":null,"weekday":5,"has_seats":true,"negated":false,"other_person":false,"explicit_request":false}
"Add CS201 for my friend." -> {"intent":"add_course","course":"CS201","section":null,"weekday":null,"has_seats":false,"negated":false,"other_person":true,"explicit_request":true}
"I took CS101 last year." -> {"intent":"unsupported","course":"CS101","section":null,"weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":false}"""
# The same contract for Traditional Chinese messages: identical keys and intents, Chinese examples.
CHINESE_PROMPT = """You read ONE Traditional Chinese message from a university student in Taiwan and extract their
course-registration request. Return only a JSON object with these keys: intent, course, section, weekday, has_seats,
negated, other_person, explicit_request.
Never answer the student, never translate, never invent course codes or names, never output SQL.
intent values:
- add_course: 學生要求現在加選、登記、選修或報名一門課（加選、登記、選修、把課加進課表、我想修）。
- drop_course: 學生要求現在退選、退掉一門課，或取消一門課的初選登記（退選、退掉、取消登記、取消選課）。
- check_eligibility: 學生問自己能不能修或加選某門課（我可以加選…嗎、我能修…嗎）。
- my_timetable: 學生問自己的課表、已選的課或學分。
- search_courses: 學生要找課、列出班別或剩餘名額。
- registration_status: 學生問選課日期、截止時間或目前階段。
- rules: 學生問選課規則（學分上限、衝堂、先修）。
- greeting: 打招呼、道謝或閒聊。
- unsupported: 其他。
course: the course code (like CS101) or the course name copied exactly from the message (keep Chinese characters);
do not include the section, the school or 的; null when no course is named.
section: the section label only when stated, e.g. 「A 班」-> "A", 「第 01 班」-> "01", else null.
weekday: 星期一=1 ... 星期日=7 when a day is named, else null.
has_seats: true when the student asks for open seats (名額、空位).
negated: true when the student says NOT to do something (不要、不用、不想、別).
other_person: true when the request is for someone else (朋友、同學、其他學生).
explicit_request: true only when the student directly asks you to add or drop now, in any polite or casual wording
(我要加選…、請幫我退選…、可以幫我加選…嗎). false for questions about ability (我可以…嗎), past events, plans and
hypotheticals.
Examples:
"我要加選 CS101 A 班" -> {"intent":"add_course","course":"CS101","section":"A","weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":true}
"幫我把資料結構退掉" -> {"intent":"drop_course","course":"資料結構","section":null,"weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":true}
"可以幫我加選程式設計嗎？" -> {"intent":"add_course","course":"程式設計","section":null,"weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":true}
"我可以修 CS201 嗎？" -> {"intent":"check_eligibility","course":"CS201","section":null,"weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":false}
"請取消我 EE101 B 班的初選登記" -> {"intent":"drop_course","course":"EE101","section":"B","weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":true}
"不要退選 CS101" -> {"intent":"drop_course","course":"CS101","section":null,"weekday":null,"has_seats":false,"negated":true,"other_person":false,"explicit_request":false}
"幫我朋友加選 CS201" -> {"intent":"add_course","course":"CS201","section":null,"weekday":null,"has_seats":false,"negated":false,"other_person":true,"explicit_request":true}
"星期五還有名額的課有哪些？" -> {"intent":"search_courses","course":null,"section":null,"weekday":5,"has_seats":true,"negated":false,"other_person":false,"explicit_request":false}
"我上學期修過 CS101" -> {"intent":"unsupported","course":"CS101","section":null,"weekday":null,"has_seats":false,"negated":false,"other_person":false,"explicit_request":false}"""
PROMPTS = {'en': SYSTEM_PROMPT, 'zh': CHINESE_PROMPT}
# Inference metrics label each model call by its language (llm/llm_metrics.py).
PURPOSES = {'en': 'english_intent', 'zh': 'chinese_intent'}


# 測試替身（CHAT_STUB=true）：用固定規則產生意圖，讓測試結果可重現。
def stub_intent(message, language='en'):
    """Deterministic test double for the model (CHAT_STUB=true). It never decides on its own
    whether a write is allowed; the same guards run after it as after the real model."""
    if language == 'zh':
        return stub_intent_chinese(message)
    lower = message.lower().replace('add/drop', 'add-drop period')
    signals = analyze(message)
    course = signals.codes[0] if signals.codes else None
    if course is None:
        match = re.search(r"\b(?:in|into|from|add|drop|take|remove)\s+(?!me\b)([a-z][a-z &]{2,60}?)"
                          r"(?=\s*(?:,|\.|\?|!|$|\bsection\b|\bfrom\b|\bplease\b|\bnow\b))", lower)
        course = match[1].strip() if match else None
    day = next((index + 1 for index, name in enumerate(
        ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')) if name in lower), None)
    if re.search(r'(?<![-/])\b(drop|remove|withdraw|unenroll|unregister|cancel|take me out|get me out)\b', lower):
        intent = 'drop_course'
    elif re.search(r'\b(enroll|register|add|sign me up|take|join|put me in|get me into)\b(?!-drop)', lower):
        intent = 'add_course'
    elif re.search(r'\b(timetable|schedule|my courses|my credits|enrolled in)\b', lower):
        intent = 'my_timetable'
    elif re.search(r'\b(find|list|search|seats|sections|which courses|show courses)\b', lower):
        intent = 'search_courses'
    elif re.search(r'\b(when|deadline|period|phase|open)\b', lower):
        intent = 'registration_status'
    elif re.search(r'\b(rule|limit|conflict|prerequisite)', lower):
        intent = 'rules'
    elif re.search(r'\b(hi|hello|hey|thanks|thank you)\b', lower):
        intent = 'greeting'
    else:
        intent = 'unsupported'
    return {'intent': intent, 'course': course, 'section': next((label for label in signals.sections if len(label) <= 32), None),
            'weekday': day, 'has_seats': 'seat' in lower, 'negated': signals.negated,
            'other_person': signals.third_party, 'explicit_request': signals.explicit}


ZH_STUB_TARGETS = (
    re.compile(r'把\s*(?P<c>[^，,。！!?？「」『』]+?)\s*(?:第?\s*[A-Za-z0-9]{1,3}\s*班)?\s*(?:的)?'
               r'(?:加選|退選|退掉|加進|加入|加到|登記|取消)'),
    re.compile(r'(?:加選|退選|退掉|退課|選修|(?:(?<=[要想能])|(?<=可以))修(?!過|改)|取消(?:初選)?登記|取消選課|取消|登記)\s*(?:初選)?\s*'
               r'[:：、，,]?\s*(?P<c>[^，,。！!?？「」『』]+?)\s*(?:第?\s*[A-Za-z0-9]{1,3}\s*班)?\s*'
               r'(?:的?(?:初選登記|登記|選課|這門課))?\s*(?:嗎|呢|吧)?\s*[。！!?？]*$'),
)


# 中文的測試替身：依動詞判斷意圖，從句子抓出課號或課名。
def stub_intent_chinese(message):
    text_value = normalize('NFKC', message)
    signals = analyze(message, 'zh')
    course = signals.codes[0] if signals.codes else None
    if course is None:
        for pattern in ZH_STUB_TARGETS:
            match = pattern.search(text_value)
            if match and match['c'].strip() not in VAGUE:
                course = match['c'].strip()
                break
    day = next((index + 1 for index, name in enumerate('一二三四五六日') if f'星期{name}' in text_value
                or f'週{name}' in text_value), None)
    if re.search(r'退選|退掉|退課|取消', text_value):
        intent = 'drop_course'
    elif re.search(r'加選|登記|選修|加入|加進|加到|報名|(?:(?<=[要想能])|(?<=可以))修(?!過|改)', text_value):
        intent = 'add_course'
    elif re.search(r'課表|學分', text_value):
        intent = 'my_timetable'
    elif re.search(r'查|找|列出|名額|空位|有哪些', text_value):
        intent = 'search_courses'
    elif re.search(r'什麼時候|何時|截止|期間|階段|開始', text_value):
        intent = 'registration_status'
    elif re.search(r'規則|上限|衝堂|先修', text_value):
        intent = 'rules'
    elif re.search(r'你好|謝謝|哈囉|嗨', text_value):
        intent = 'greeting'
    else:
        intent = 'unsupported'
    return {'intent': intent, 'course': course, 'section': next((label for label in signals.sections if len(label) <= 32), None),
            'weekday': day, 'has_seats': bool(re.search(r'名額|空位', text_value)), 'negated': signals.negated,
            'other_person': signals.third_party, 'explicit_request': signals.explicit}


# 呼叫 Llama 解析意圖（或使用測試替身），回傳驗證後的 Intent 與模型證據（token 數、耗時）。
async def parse_intent(message, language='en'):
    """Return the validated intent and evidence of where it came from.

    With CHAT_STUB=true no request leaves the application and the evidence says so. Otherwise
    the evidence holds what the model server reported about this inference.
    """
    if settings.chat_stub:
        raw, evidence = stub_intent(message, language), {'stub': True}
    else:
        evidence = {}
        raw = await llama.chat_json(PROMPTS[language], message, INTENT_SCHEMA, meta=evidence,
                                    purpose=PURPOSES[language])
    try:
        intent = Intent.model_validate(raw)
    except ValidationError:
        raise llama.LlamaError('LLAMA_INVALID_OUTPUT') from None
    return intent, {**evidence, 'output': intent.model_dump(include=INTENT_TRACE_FIELDS)}


# 中文完整指令（「我要加選 CS101 A 班」）由本機規則轉成意圖，不呼叫模型。
def local_intent(command):
    return Intent(intent='add_course' if command.operation == 'add' else 'drop_course',
                  course=command.target or None, section=command.section_no, explicit_request=True)


# 有沒有可用的語言模型（或測試替身）。
def model_ready():
    return settings.chat_stub or bool(settings.llama_base_url)


# 回覆中顯示的模型名稱（測試替身時標示 stub）。
def model_label():
    return 'stub (CHAT_STUB)' if settings.chat_stub else settings.llama_model


# 移除空白與標點，方便比對課號 / 課名。
# ---- grounding and section resolution ---------------------------------------------------------
def compact(value):
    return re.sub(r'[\s\-_.,]', '', normalize_name(value or ''))


LIST_END = r'(?=\s*[.!?。！？]*$)'
COURSE_LIST = re.compile(r'\b(?:and|or|plus|as\s+well\s+as)\s+(?:the\s+)?'
                         rf'(?!(?:thanks|thank\s+you|cheers|please|pls){LIST_END})[a-z][\w-]*(?:\s+[a-z]|{LIST_END})|'
                         rf'(?:和|與|及|跟|或|以及|還有|、)\s*[\u3400-\u9fff](?:[\u3400-\u9fff]|{LIST_END})', re.I)
LIST_PREFIX = re.compile(r'(?:\b(?:and|or|plus|as\s+well\s+as)\s+(?:the\s+)?|'
                         r'[和與及跟或]|以及|還有)\s*$', re.I)


def catalog_mentions(db, state):
    """Find complete course names/aliases in the original request scoped to the term catalog."""
    source = normalize('NFKC', state['message']).casefold()
    positions = [index for index, char in enumerate(source) if not char.isspace() and char not in '-_.,']
    message = ''.join(source[index] for index in positions)
    _, course_text = section_labels(source, state['language'])
    code_text = compact(course_text)
    term_courses = select(Section.course_id).where(Section.term_id == state['term_id'])
    rows = db.execute(select(Course.id, Course.code, Course.title, CourseAlias.normalized_alias)
                      .outerjoin(CourseAlias, CourseAlias.course_id == Course.id)
                      .where(Course.id.in_(term_courses)))
    names = {}
    for course_id, code, title, alias in rows:
        # A code-shaped section label was removed by section_labels and is not a second request.
        candidates = (title, alias, code if compact(code) in code_text else None)
        for value in candidates:
            key = compact(value)
            if len(key) >= (3 if key.isascii() else 2):
                names.setdefault(key, set()).add(course_id)

    matches = []
    for name, course_ids in names.items():
        for match in re.finditer(re.escape(name), message):
            start, end = positions[match.start()], positions[match.end() - 1] + 1
            # English aliases stored without spaces still need word boundaries in the request.
            if ((start and name[0].isascii() and re.fullmatch(r'[a-z0-9]', source[start - 1]))
                    or (end < len(source) and name[-1].isascii() and re.fullmatch(r'[a-z0-9]', source[end]))):
                continue
            matches.append((start, end, course_ids))

    # A complete title takes precedence over shorter aliases inside it.
    distinct = []
    for start, end, course_ids in sorted(matches, key=lambda item: (-(item[1] - item[0]), item[0])):
        if all(end <= left or start >= right for left, right, _ in distinct):
            distinct.append((start, end, course_ids))
    if not distinct:
        return None, False

    common = set.intersection(*(ids for _, _, ids in distinct))
    # Disjoint course names and a trailing list item both make a single-course write ambiguous.
    left = min(start for start, _, _ in distinct)
    right = max(end for _, end, _ in distinct)
    tail = SECTION_TOKEN.sub(' ', source[right:])
    if state['language'] == 'zh':
        tail = ZH_SECTION_TOKEN.sub(' ', tail)
    return common, not common or bool(LIST_PREFIX.search(source[:left]) or COURSE_LIST.search(tail))


# 防捏造：模型給的課程必須出現在原句中；原句有明確課號時優先採用。
# 班別只取學生自己寫的：寫了一個就照原文（「AB 班」這種不存在的班號也照原文，之後會找不到而請學生選）；
# 寫了兩個以上就標為 unclear，必須由學生點選，不會自動挑一班。
def grounded_target(intent, signals, message):
    """Return (course, section, unclear). The course must appear in the message; explicit codes win.

    The section is what the student wrote. A label that is not valid ("section AB") is kept as
    written so that it matches nothing and the student is asked to choose: the agent never falls
    back to another section. Two different sections in one message also need an explicit choice.
    """
    course = intent.course
    if course and (compact(course) not in compact(message) or compact(course) in VAGUE):
        course = None
    if signals.codes and (course is None or compact(course) not in {compact(code) for code in signals.codes}):
        course = signals.codes[0] if len(signals.codes) == 1 else course
    named = signals.sections
    section, unclear = (named[0], False) if len(named) == 1 else (None, len(named) > 1)
    if not named and UNPARSED_ZH_SECTION.search(normalize('NFKC', message)):
        unclear = True
    return course, section, unclear


# 比較兩個班別代號是否相同（"1" 與 "01" 視為相同）。
def same_section_no(left, right):
    left, right = normalize_section_no(left), normalize_section_no(right)
    return left == right or (left.isdecimal() and right.isdecimal() and int(left) == int(right))


def catalog_target(db, term_id, course, section):
    """Read CS101A as shorthand for section A only when CS101A is not a course in this term."""
    if not course or section is not None:
        return course, section
    match = re.fullmatch(rf'({CODE_STEM})([A-Za-z])', course.strip())
    if match:
        codes = db.scalars(select(Course.code).join(Section, Section.course_id == Course.id)
                           .where(Section.term_id == term_id).distinct())
        if not any(compact(code) == compact(course) for code in codes):
            return match[1], match[2].upper()
    return course, section


# 找出符合的班別：回傳（完全符合, 部分符合）；退選時只找學生自己已選上或已登記的班。
def match_sections(db, term_id, hint, section_no, *, enrolled_by=None, pending_by=None, school=None, course_ids=None):
    """Return (exact, partial) section IDs, optionally restricted to a student's ENROLLED sections
    (add/drop) or PENDING initial registrations.

    The hint may start with a school (台科大、NTU…) or a department (電子系的…), as in
    「台科大電子系的高等計算機結構」; both narrow the search. A partial match needs three letters
    or two Chinese characters, so 「程式」 still finds 程式設計.
    """
    hint, section_no = catalog_target(db, term_id, hint, section_no)
    stmt = (select(Section.id, Section.section_no, Course.id, Course.code, Course.title,
                   Department.code, Department.name, School.code)
            .join(Course, Course.id == Section.course_id)
            .join(Department, Department.id == Course.department_id)
            .join(School, School.id == Department.school_id)
            .where(Section.term_id == term_id).order_by(Course.code, Section.section_no, Section.id))
    if course_ids is not None:
        stmt = stmt.where(Course.id.in_(course_ids))
    if enrolled_by is not None:
        stmt = stmt.join(Enrollment, Enrollment.section_id == Section.id).where(
            Enrollment.student_id == enrolled_by, Enrollment.term_id == term_id, Enrollment.status == 'ENROLLED')
    if pending_by is not None:
        stmt = stmt.join(Application, Application.section_id == Section.id).where(
            Application.student_id == pending_by, Application.term_id == term_id, Application.status == 'PENDING')
    rows = db.execute(stmt).all()
    key = normalize_name(hint) if hint is not None else None
    if key is not None:
        key, named_school = school_prefix(key)
        # A recognized school prefix is a constraint, even if it leaves zero matching courses.
        school = named_school or school
    if school:
        rows = [row for row in rows if row[7] == school]
    if section_no is not None:
        rows = [row for row in rows if same_section_no(row[1], section_no)]
    if key is None:
        return [], [row[0] for row in rows]
    qualifier = department_qualifier(db, key)
    if qualifier:
        key = key[len(qualifier):].removeprefix('的')
        rows = [row for row in rows if qualifier in department_names(row[5], row[6], row[7])]
    if not key:
        return [], []
    loose = compact(key)
    long_enough = len(loose) >= 3 or (bool(CJK.search(key)) and len(key) >= 2)
    exact_alias = set(db.scalars(select(CourseAlias.course_id).where(CourseAlias.normalized_alias.in_({key, loose}))))
    partial_alias = set(db.scalars(select(CourseAlias.course_id).where(
        CourseAlias.normalized_alias.contains(key, autoescape=True)))) if long_enough else set()
    exact, partial = [], []
    for section_id, _number, course_id, code, title, *_ in rows:
        code_key, title_key = compact(code), normalize_name(title)
        if loose == code_key or key == title_key or course_id in exact_alias:
            exact.append(section_id)
        elif long_enough and (loose in code_key or key in title_key or course_id in partial_alias):
            partial.append(section_id)
    return exact, partial


# 課名前面的系所（「電子系的高等計算機結構」的「電子系」）；沒有就回 None。
def department_qualifier(db, key):
    departments = db.execute(select(Department, School.code).join(School, School.id == Department.school_id)).all()
    qualifiers = {name for department, school in departments
                  for name in department_names(department.code, department.name, school)
                  if name.endswith(('系', '所', '班'))}
    return next((name for name in sorted(qualifiers, key=lambda name: (-len(name), name))
                 if key.startswith(name) and key != name), None)


# ---- replies in the student's language ---------------------------------------------------------
TEXT = {
    'choose_term': ('請先選擇學期。', 'Please choose a term first.'),
    'key_required': ('直接加選或退選需要 Idempotency-Key。',
                     'Adding or dropping through the assistant needs an Idempotency-Key.'),
    'choice_invalid': ('班別已變動，請重新查詢並選擇。', 'That choice no longer matches your request. Please ask again.'),
    'initial_closed': ('目前未開放初選登記，你的正式課表沒有變更。',
                       'Initial registration is not open now. Your timetable was not changed.'),
    'initial_cancel_closed': ('目前不是初選期間，沒有可取消的初選登記。你的正式課表沒有變更。',
                              'Initial registration is not open now, so there is no pending registration to cancel. '
                              'Your timetable was not changed.'),
    'section_unknown': ('找不到你指定的班別「{no}」，請從下列班別中選擇。',
                        'I could not find section "{no}" of that course. Please choose one of these sections.'),
    'busy': ('選課服務正在處理其他請求，請重送同一操作。',
             'Registration is busy with another request. Please resend the same request.'),
    'not_in_timetable': ('你的正式課表中沒有符合的班別，請確認課名或課號。', 'That course is not in your current timetable.'),
    'nothing_to_drop': ('你的正式課表中沒有可退選的課。', 'Your timetable has no enrolled courses to drop.'),
    'not_found': ('這個學期查不到符合的班別，請提供課號，例如「CS101 A 班」。',
                  'I could not find a section matching that course in this term. '
                  'Please give the course code, e.g. "CS101 section A".'),
    'several': ('找到多個符合的班別，請選擇要{verb}的一班。', 'Several sections match. Choose the one to {verb}.'),
    'confirm_one': ('請確認要{verb}的班別。', 'Please confirm the section to {verb}.'),
    'added': ('已加選 {place} 的 {label}（{credits} 學分，{meetings}）。本學期正式選課合計 {total} 學分，上限 {limit} 學分。'
              '選課確認信已排入 Gmail 寄送。',
              'Done. You are now enrolled in {label} at {place} ({credits} credits, {meetings}). Your registered total is '
              '{total} of {limit} credits. A confirmation email has been queued for delivery through Gmail.'),
    'dropped': ('已退選 {place} 的 {label}，名額已釋出。本學期正式選課合計 {total} 學分，上限 {limit} 學分。',
                'Done. You have dropped {label} at {place}. Your registered total is now {total} of {limit} credits, '
                'and the seat has been released.'),
    'initial_several': ('目前是初選，找到多個符合的班別，請選擇要登記的一班。名額在分發時決定。',
                        'Initial registration is open. Several sections match; choose the one to register for. '
                        'Seats are assigned at allocation.'),
    'initial_confirm': ('目前是初選，請確認要登記的班別。', 'Initial registration is open. Please confirm the section to register for.'),
    'registered': ('已登記初選 {place} 的 {label}，目前為待分發。初選截止後依分發結果公布，錄取才會成為正式選課；截止前可以取消登記。',
                   'Done. You are registered for {label} at {place} in initial registration (pending allocation). Seats are '
                   'assigned when the allocation is published; you can cancel before the initial registration '
                   'period ends.'),
    'not_pending': ('你的初選登記中沒有符合的班別，請確認課名或課號。', 'That course is not among your pending initial registrations.'),
    'nothing_pending': ('你目前沒有可取消的初選登記。', 'You have no pending initial registrations to cancel.'),
    'cancel_several': ('找到多個符合的初選登記，請選擇要取消的一班。', 'Several of your registrations match. Choose the one to cancel.'),
    'cancel_confirm': ('請確認要取消登記的班別。', 'Please confirm the registration to cancel.'),
    'cancelled': ('已取消初選登記：{place} 的 {label}。初選截止前可以重新登記。',
                  'Done. Your initial registration for {label} at {place} has been cancelled. You can register again before '
                  'the initial registration period ends.'),
    'phase_line': ('{term} 目前階段：{phase}。', '{term}: current phase is {phase}.'),
    'period_line': ('{name}：{start} 至 {end}（臺北時間，截止時刻不再受理）。',
                    '{name}: {start} to {end} (Taipei time; closes at the end time).'),
    'timetable_head': ('你的正式選課：', 'Your enrolled courses:'),
    'none': ('• 沒有', '• none'),
    'timetable_row': ('• {label}（{credits} 學分）：{meetings}', '• {label} ({credits} credits): {meetings}'),
    'pending_row': ('• {label}（待分發）', '• {label} (pending allocation)'),
    'total': ('本學期正式選課合計 {total} 學分，上限 {limit} 學分。', 'Registered total: {total} of {limit} credits.'),
    'no_change': ('好的，我沒有變更你的選課。', 'Okay. I did not change your registration.'),
    'is_pending': ('有的，{label} 是你的初選登記。要取消請說「幫我取消登記 {code} {no} 班」。',
                   'Yes. {label} is one of your pending initial registrations. Say '
                   '"Please cancel my initial registration for {code} section {no}." to cancel it.'),
    'enrolled_closed': ('{label} 在你的課表中，但目前不是加退選期間。', '{label} is in your timetable, but add/drop is not open now.'),
    'can_drop': ('有的，{label} 在你的課表中，目前開放加退選。要退選請說「我要退選 {code} {no} 班」。',
                 'Yes. {label} is in your timetable and add/drop is open. '
                 'Say "Please drop {code} section {no}." to drop it.'),
    'which_eligibility': ('請問是哪一門課？請提供課號，例如「我可以加選 CS101 A 班嗎？」',
                          'Which course do you mean? Please give its code, for example "Can I take CS101 section A?"'),
    'eligibility_several': ('找到多個班別。可以打開其中一班查看，或指定班別，例如「我可以加選 CS101 A 班嗎？」',
                            'Several sections match. Open one to check it, or name the section, '
                            'for example "Can I take CS101 section A?"'),
    'eligible_initial': ('可以。{label}：目前符合初選登記條件，名額在分發時決定；送出時會再檢查一次所有規則。'
                         '要登記請說「我要登記初選 {code} {no} 班」。',
                         'Yes. You can register for {label} in initial registration now; seats are assigned when '
                         'the allocation is published. Submitting re-checks every rule. Say "Please register me for '
                         '{code} section {no} in initial registration." to register.'),
    'eligible': ('可以。{label}：目前符合加選條件，送出時會再檢查一次所有規則。要加選請說「我要加選 {code} {no} 班」。',
                 'Yes. You can add {label} right now. Submitting re-checks every rule; say "Please enroll me in '
                 '{code} section {no}." to add it.'),
    'not_open': ('目前不行：初選與加退選都沒有開放（目前階段：{phase}）。',
                 'Not right now: neither initial registration nor add/drop is open (current phase: {phase}).'),
    'not_now': ('目前不行（{phase}）：{reason}', 'Not right now ({phase}): {reason}'),
    'no_course_sections': ('本學期沒有符合這門課的公開班別。', 'No public sections match that course in this term.'),
    'no_sections': ('查無符合條件的公開班別，請減少條件再試。', 'No public sections match those conditions. Try fewer filters.'),
    'found': ('找到 {count} 個班別（最多顯示 20 筆）：', 'Found {count} section(s) (showing up to 20):'),
    'search_row': ('• {code} {title} {no} 班｜{school} {department}｜{meetings}｜剩餘 {remaining}/{capacity} 名',
                   '• {code} {title} {no} | {school} {department} | {meetings} | {remaining}/{capacity} seats left'),
    'search_closed': ('｜未開放', ' | not open'),
    'privacy': ('我只能處理你本人的選課，無法查看或變更其他同學的課程或成績。',
                "I can only act on your own registration. I cannot view or change another student's courses or grades."),
    'confirm_explicit': ('我沒有變更任何選課。要加選或退選，請直接指定一門課，例如「我要加選 CS101 A 班」或「幫我退選 CS101 A 班」。',
                         'I did not change anything. To add or drop a course, ask directly for one course, '
                         'for example "Please enroll me in CS101, section A." or "Please drop CS101 A."'),
    'one_at_a_time': ('我一次只能加選或退選一門課，請分開送出。',
                      'I can add or drop one course per request. Please send each course separately.'),
    'which_course': ('請問要加選哪一門課？請提供課號與班別，例如「我要加選 CS101 A 班」。',
                     'Which course would you like to add? Please give the course code and section, '
                     'for example "Please enroll me in CS101, section A."'),
    'hello': ('你好！', 'Hello! '),
    'conflicts': ('衝堂的班別：{labels}。', ' Conflicts with: {labels}.'),
    'over_limit': ('加選後合計 {total} 學分，你的上限是 {limit} 學分。',
                   ' It would bring you to {total} credits; your limit is {limit}.'),
    'unavailable_tail': ('選課沒有被更改，也可以到課程查詢或我的課表操作。',
                         ' Your registration was not changed. You can still add or drop courses on the web page.'),
    'generic_error': ('無法完成這個請求。', 'The request could not be completed.'),
}
VERBS = {'add': ('加選', 'add'), 'drop': ('退選', 'drop')}
# Service errors carry Chinese messages; English replies use these instead.
ENGLISH_ERRORS = {
    **i18n.REASONS['en'],
    'IDEMPOTENCY_KEY_REUSED': 'This request key was already used for a different request. Please send it again.',
    'IDEMPOTENCY_KEY_REQUIRED': TEXT['key_required'][1],
    'CHAT_CHOICE_INVALID': TEXT['choice_invalid'][1],
    'ENROLLMENT_BUSY': TEXT['busy'][1],
    'TERM_NOT_FOUND': 'That term is not published.',
    'TERM_INELIGIBLE': 'You are not eligible to register in this term.',
    'APPLICATION_EXISTS': i18n.REASONS['en']['APPLICATION_EXISTS'],
}


# 依回覆語言取出一句話並代入參數。
def say(language, key, **values):
    zh, en = TEXT[key]
    return (en if language == 'en' else zh).format(**values)


# 班別的顯示文字：中文「CS101 程式設計 A 班」，英文 "CS101 Programming, section A"。
def section_label(section, language='en'):
    title = i18n.course_title(section['code'], section['title'], language)
    if language == 'en':
        return f'{section["code"]} {title}, section {section["section_no"]}'
    return f'{section["code"]} {title} {section["section_no"]} 班'


# 開課學校與系所，例如「國立臺灣師範大學 資訊工程學系碩士班」；三校有同名課程，成功訊息一併寫出。
def section_place(section, language='en'):
    school = i18n.school_name(section.get('school_code'), section.get('school_name'), language)
    department = i18n.department_name(section.get('department_name'), language)
    return ', '.join(filter(None, (school, department))) if language == 'en' else ' '.join(filter(None, (school, department)))


# 「課程查詢」來源連結（標題跟著回覆語言）。
def search_link(term_id, language='en'):
    return source(term_id, title=i18n.pick(language, '課程查詢', 'Course search'))


# 學分顯示成一位小數，例如 3.0。
def credits_text(value):
    return f'{Decimal(value):.1f}'


# 時間轉成臺北時間字串。
def taipei(value):
    return value.astimezone(TAIPEI).strftime('%Y-%m-%d %H:%M')


# 「我的課表」來源連結。
def timetable_links(term_id, language='en'):
    return source(term_id, title=i18n.pick(language, '我的課表', 'My timetable'),
                  url='/timetable?' + urlencode({'term': term_id}))


# 回覆底下的網頁連結（課程查詢、我的課表），讓學生也能用網頁完成。
def web_sources(term_id, language='en'):
    return [source(term_id, title=i18n.pick(language, '課程查詢（網頁加退選）', 'Course search (web add/drop)')),
            source(term_id, title=i18n.pick(language, '我的課表', 'My timetable'),
                   url='/timetable' + (f'?{urlencode({"term": term_id})}' if term_id else ''))]


# 「我的選課」來源連結。
def applications_link(term_id, language='en'):
    return source(term_id, title=i18n.pick(language, '我的選課', 'My registrations'),
                  url='/applications?' + urlencode({'term': term_id}))


# 連到單一班別的來源連結（標題用回覆語言的課名）。
def section_source(term_id, section, language):
    return source(term_id, section['id'] if 'id' in section else section.get('section_id'),
                  f'{section["code"]} {i18n.course_title(section["code"], section["title"], language)}')


# 多個班別符合時，組出最多 5 個候選班別給前端顯示按鈕（名稱用回覆語言）。
def choices_payload(db, term, section_ids, action, language='en', *, registration=None):
    rows = reg.section_rows(db, section_ids[:5])
    return {
        'choices': [{**i18n.localize_row({key: row[key] for key in (
            'id', 'code', 'title', 'school_code', 'school_name', 'department_name', 'section_no',
            'meetings', 'remaining', 'is_selectable', 'credits', 'instructor_name')}, language),
            'section_id': row['id']} for row in rows],
        'choice_total': len(section_ids), 'choice_action': action,
        'registration': registration or reg.registration_status(db, term),
    }


# 寫入成功後回傳給前端的 action（課名、學校、系所用回覆語言）。
def action_payload(section, language, **values):
    row = i18n.localize_row(section, language)
    return {**values, 'section_id': values.get('section_id'), 'course_code': row['code'],
            'school_code': row['school_code'], 'school_name': row['school_name'],
            'department_name': row['department_name'], 'course_title': row['title'],
            'section_no': row['section_no'], 'remaining': row['remaining']}


# LangGraph 狀態：在各節點之間傳遞的資料（訊息、語言、意圖、訊號、路由、使用的工具、結果）。
# ---- graph ------------------------------------------------------------------------------------
class AgentState(TypedDict, total=False):
    user: dict
    message: str
    language: str
    command: Any
    term_id: str | None
    request_id: str
    request_key: str | None
    digest: str | None
    selected_section: str | None
    choice_key: str | None
    channel: str
    deadline: float | None
    intent: Intent
    signals: Signals
    course: str | None
    section: str | None
    section_unclear: bool
    initial_only: bool
    route: str
    reply: str
    tools: list[str]
    llm: dict
    result: dict


# 送給模型的訊息：和查詢助理相同，先遮蔽學生本人的帳號、姓名、學號、電子郵件等個資。
# 把關與比對仍用原句（課號不會被遮蔽）；測試替身不離開程式，直接讀原句。
def model_input(state):
    if settings.chat_stub:
        return state['message']
    with SessionLocal() as lookup:
        return redact(lookup, state['user'], state['message'], state['language'])


# LangGraph 節點 1「understand」：請 Llama 解析意圖（中文完整指令改用本機規則），並用規則抽出 Signals。
async def understand(state):
    message, language, command = state['message'], state['language'], state.get('command')
    if command is not None and (command.target or command.choose_own or not model_ready()):
        intent = local_intent(command)
        evidence = {'local_rules': True, 'output': intent.model_dump(include=INTENT_TRACE_FIELDS)}
        tool = 'rules.parse_command'
    else:
        intent, evidence = await parse_intent(model_input(state), language)
        tool = 'stub.parse_intent' if evidence.get('stub') else 'llama.parse_intent'
    signals = analyze(message, language)
    course, section, unclear = grounded_target(intent, signals, message)
    if (command is not None and command.section_no and not signals.sections and section is None
            and compact(course) == compact(command.target)):
        section = command.section_no.upper()
    # A request that names initial registration (初選、登記, "initial registration") only registers or
    # cancels a pending registration; outside that period it changes nothing (see registration_tool).
    initial_only = bool(command is not None and command.initial_only) or signals.initial
    return {'intent': intent, 'llm': evidence, 'signals': signals, 'course': course, 'section': section,
            'section_unclear': unclear, 'initial_only': initial_only, 'tools': [*state.get('tools', []), tool]}


# LangGraph 節點 2「decide」：規則把關。只有「明確、第一人稱、單一課程、無否定 / 條件 / 引述 / 他人」才允許寫入。
def decide(state):
    intent, signals = state['intent'], state['signals']
    kind = intent.intent
    # 把關 1：替別人操作 → 拒絕（隱私保護）
    if signals.third_party or intent.other_person:
        return {'route': 'reply', 'reply': 'privacy'}
    if kind in WRITE_INTENTS:
        # Llama judges whether the student asked for the change now; the regex accepts common
        # imperative forms. The checks below can still veto the write.
        explicit = signals.explicit or intent.explicit_request
        question = signals.question or (signals.question_mark and not explicit)
        # 把關 2：否定句（"don't drop"、「不要退選」）→ 不寫入，只回覆
        if signals.negated or intent.negated:
            return {'route': 'read', 'reply': 'no_change'}
        if question:
            return {'route': 'read', 'reply': 'eligibility' if kind == 'add_course' else 'drop_check'}
        # 把關 3：條件句、引述句 → 請學生明確再說一次
        if signals.conditional or signals.quoted:
            return {'route': 'reply', 'reply': 'confirm_explicit'}
        # 把關 4：一次只處理一門課
        if signals.multiple:
            return {'route': 'reply', 'reply': 'one_at_a_time'}
        if not explicit or signals.actions != {kind}:
            return {'route': 'reply', 'reply': 'confirm_explicit'}
        if state.get('course') is None and kind == 'add_course':
            return {'route': 'reply', 'reply': 'which_course'}
        return {'route': 'write'}
    if kind == 'check_eligibility':
        return {'route': 'read', 'reply': 'eligibility'}
    if kind in READ_INTENTS:
        return {'route': 'read', 'reply': kind}
    return {'route': 'reply', 'reply': kind}


# 組出回覆的共同欄位（模式、文字、語言、來源、request_id、時間、追蹤資訊）。
def base_result(state, mode, answer, sources, **extra):
    return {'mode': mode, 'answer': answer, 'sources': sources, 'request_id': state['request_id'],
            'language': state.get('language', 'en'),
            **({'transcript': state['message'], 'transcript_status': 'CLEAR'}
               if state.get('channel') == 'CHAT_VOICE' else {}),
            'as_of': extra.pop('as_of', None) or datetime.now(timezone.utc),
            'agent': agent_trace(state, extra.pop('tools', state.get('tools', []))), **extra}


# 把錯誤代碼（如 TIME_CONFLICT、CREDIT_LIMIT_EXCEEDED）轉成回覆語言的說明，衝堂時列出衝突的班別。
def error_payload(code, term_id, section_id=None, details=None, db=None, language='en'):
    details = dict(details or {})
    message = i18n.REASONS[language].get(code, say(language, 'generic_error'))
    if db is not None and code == 'TIME_CONFLICT' and details.get('conflicting_section_ids'):
        rows = reg.section_rows(db, details['conflicting_section_ids'])
        details['conflicting_sections'] = [
            {'section_id': row['id'], 'code': row['code'],
             'title': i18n.course_title(row['code'], row['title'], language), 'section_no': row['section_no']}
            for row in rows]
        message += say(language, 'conflicts', labels=i18n.pick(language, '、', '; ').join(
            section_label(row, language) for row in rows))
    if code == 'CREDIT_LIMIT_EXCEEDED' and 'total_credits' in details:
        message += say(language, 'over_limit', total=credits_text(details['total_credits']),
                       limit=credits_text(details['credit_limit']))
    sources = ([source(term_id, section_id, i18n.pick(language, '查看班別與選課入口', 'View this section on the web'))]
               if section_id else [])
    return {**details, 'section_id': section_id, 'sources': sources + web_sources(term_id, language),
            'language': language, 'message': message}


# 回覆附帶的追蹤資訊：圖名稱、模型、意圖、依序使用的工具。
def agent_trace(state, tools):
    return {'graph': GRAPH_NAME, 'model': model_label(), 'intent': state['intent'].intent, 'tools': tools,
            'llm': state.get('llm')}


# 把選課服務拋出的錯誤轉成回覆語言的錯誤後再拋出。
def raise_localized(error, state, term_id, section_id, db, agent=None):
    language = state.get('language', 'en')
    payload = error_payload(error.code, term_id, section_id, error.details, db, language)
    if agent is not None:
        payload['agent'] = agent
    message = payload.pop('message')
    if error.code not in i18n.REASONS[language]:
        message = error.message
    raise DomainError(error.status, error.code, message, payload) from None


# 寫入時記在稽核紀錄裡的來源（哪個 Agent、哪個模型、哪種語言）。
def audit_extra(state):
    local = (state.get('llm') or {}).get('local_rules')
    return {'agent': GRAPH_NAME, 'model': 'local rules' if local else model_label(), 'language': state['language']}


def confirm_section_choice(db, state, registration):
    """Validate and consume an offer under the student's lock, inside the write transaction."""
    term_id, language, message = state['term_id'], state['language'], state['message']
    offer = db.get(IdempotencyKey, (state['user']['student_id'], term_id, state['choice_key']))
    reply = offer.response_body if offer else {}
    section_id = state['selected_section']
    actions = PHASE_ACTIONS.get(registration['phase'], {})
    intent = next((kind for kind, action in actions.items() if action == reply.get('choice_action')), None)
    if not (intent and reply.get('choice_key') == state['choice_key'] and not reply.get('_choice_used')
            and reply['registration']['phase'] == registration['phase']
            and any(row['section_id'] == section_id for row in reply['choices'])):
        raise DomainError(409, 'CHAT_CHOICE_INVALID', say(language, 'choice_invalid'),
                          {'language': language, 'registration': registration})
    if transcript := reply.get('transcript'):
        display = redact(db, state['user'], transcript, reply.get('language') or language)
        same_message = transcript_digest(message) in {
            reply.get('_choice_message_digest', transcript_digest(transcript)), transcript_digest(display)}
    else:
        same_message = offer.request_fingerprint == fingerprint(term_id, 'CHAT_TEXT', message.encode('utf-8'))
    if not same_message:
        raise DomainError(409, 'CHAT_CHOICE_INVALID', say(language, 'choice_invalid'), {'language': language})
    offer.response_body = {**reply, '_choice_used': True}
    return intent, section_id


def match_request_sections(db, state, action, course_ids):
    student_id = state['user']['student_id']
    term_id, course, section = state['term_id'], state.get('course'), state.get('section')
    scope = {'enrolled_by': student_id if action == 'drop' else None,
             'pending_by': student_id if action == 'cancel' else None,
             'school': roadmap.mentioned_school(state['message']), 'course_ids': course_ids}
    exact, partial = match_sections(db, term_id, course, section, **scope)
    candidates = exact or partial
    if section and course and not candidates:
        alternate_exact, alternate_partial = match_sections(db, term_id, course, None, **scope)
        return None, alternate_exact or alternate_partial, say(state['language'], 'section_unknown', no=section)
    selected = exact[0] if len(exact) == 1 and not state.get('section_unclear') else None
    return selected, candidates, None


def offer_registration_choices(db, state, term, registration, candidates, action, tools, missing):
    language = state['language']
    sources = [timetable_links(term.id, language)] if action == 'drop' else [search_link(term.id, language)]
    if action == 'cancel':
        sources = [applications_link(term.id, language)]
    if not candidates:
        fallback = 'not_found'
        if action == 'drop':
            fallback = 'not_in_timetable' if state.get('course') else 'nothing_to_drop'
        if action == 'cancel':
            fallback = 'not_pending' if state.get('course') else 'nothing_pending'
        return base_result(state, 'clarify', say(language, fallback), sources, tools=tools, as_of=reg.now(db))

    if missing and state.get('section'):
        clean = redact(db, state['user'], state['message'], language)
        if normalize_section_no(state['section']) not in normalize_section_no(clean):
            missing = None
    if action in ('apply', 'cancel'):
        prefix = 'initial' if action == 'apply' else 'cancel'
        answer = missing or say(language, f'{prefix}_{"several" if len(candidates) > 1 else "confirm"}')
    else:
        verb = VERBS[action][language == 'en']
        answer = missing or say(language, 'several' if len(candidates) > 1 else 'confirm_one', verb=verb)
    response = jsonable_encoder(base_result(
        state, 'clarify', answer, sources, tools=tools, as_of=registration['as_of'], choice_key=state['request_key'],
        **choices_payload(db, term, candidates, action, language, registration=registration)))
    return record_chat(db, state['user'], term.id, state['request_key'], state['digest'], response)


# LangGraph 節點「registration_tool」（寫入工具）：在單一加鎖交易內加選或退選一門課，並保存重送紀錄。
def registration_tool(state):
    """Run one add or drop inside a single locked transaction, then record the replay."""
    user, term_id, language = state['user'], state['term_id'], state['language']
    tools = [*state['tools'], 'resolve_section']
    if term_id is None:
        return {'result': base_result(state, 'clarify', say(language, 'choose_term'), web_sources(None, language),
                                      tools=tools)}
    if not state.get('request_key'):
        raise DomainError(422, 'IDEMPOTENCY_KEY_REQUIRED', say(language, 'key_required'))
    try:
        with SessionLocal.begin() as db:
            check_deadline(state)
            db.execute(text("SET LOCAL lock_timeout = '2s'"))
            db.execute(text("SET LOCAL statement_timeout = '2s'"))
            term = reg.get_term(db, term_id, 'share')
            st = reg.student_term(db, user['student_id'], term_id, True)
            replay = replay_chat(db, user, term_id, state['request_key'], state['digest'])
            if replay is not None:
                return {'result': replay}
            registration = reg.registration_status(db, term)
            phase = registration['phase']
            if state.get('choice_key'):
                intent, section_id = confirm_section_choice(db, state, registration)
                state = {**state, 'intent': Intent(intent=intent, explicit_request=True), 'llm': {'local_rules': True}}
                tools = ['confirm_section_choice']
            else:
                intent = state['intent'].intent
            if state.get('initial_only') and phase != 'INITIAL':
                # 指定「初選」的請求只做初選登記或取消登記；不是初選期間就不變更任何選課，
                # 不會改成正式加選或退掉已選上的課。
                adding = intent == 'add_course'
                raise DomainError(409, 'REGISTRATION_CLOSED', say(language, 'initial_closed' if adding
                                                                   else 'initial_cancel_closed'), {
                    'registration': registration, 'language': language, 'agent': agent_trace(state, tools),
                    'sources': [search_link(term_id, language)] if adding else [applications_link(term_id, language),
                                                                                timetable_links(term_id, language)]})
            if phase not in PHASE_ACTIONS:
                raise DomainError(409, 'REGISTRATION_CLOSED', i18n.REASONS[language]['REGISTRATION_CLOSED'],
                                  {'registration': registration, 'sources': web_sources(term_id, language),
                                   'language': language, 'agent': agent_trace(state, tools)})
            action = PHASE_ACTIONS[phase][intent]
            if not state.get('choice_key'):
                course_ids, multiple = catalog_mentions(db, state)
                if multiple:
                    return reply({**state, 'reply': 'one_at_a_time', 'tools': tools})
                section_id, candidates, missing = match_request_sections(db, state, action, course_ids)
                if section_id is None:
                    result = offer_registration_choices(db, state, term, registration, candidates, action, tools, missing)
                    check_deadline(state)
                    return {'result': result}

            if phase == 'INITIAL':
                submit = register_initial if action == 'apply' else cancel_registration
                result = submit(state, db, term, st, section_id, tools)
                check_deadline(state)
                return {'result': result}

            try:
                if intent == 'add_course':
                    tools.append('add_course')
                    outcome = reg.add_enrollment(db, term, st, section_id, user['id'], channel=state['channel'],
                                                 extra=audit_extra(state))
                else:
                    tools.append('drop_course')
                    outcome = reg.drop_enrollment(db, term, st, section_id, user['id'], channel=state['channel'],
                                                  extra=audit_extra(state))
            except DomainError as error:
                raise_localized(error, state, term_id, section_id, db, agent_trace(state, tools))
            section, submitted_at = outcome.section, reg.now(db)
            limit = reg.effective_credit_limit(st.credit_limit)
            values = {'label': section_label(section, language), 'place': section_place(section, language),
                      'total': credits_text(outcome.total_credits),
                      'limit': credits_text(limit)}
            if intent == 'add_course':
                answer = say(language, 'added', credits=credits_text(section['credits']),
                             meetings=i18n.meeting_text(section['meetings'], language), **values)
            else:
                answer = say(language, 'dropped', **values)
            response = jsonable_encoder(base_result(
                state, intent, answer, [section_source(term_id, {**section, 'id': section_id}, language),
                                        timetable_links(term_id, language)],
                tools=tools, as_of=submitted_at, action=action_payload(
                    section, language, status=outcome.enrollment.status, term_id=term_id,
                    enrollment_id=outcome.enrollment.id, section_id=section_id,
                    total_credits=str(outcome.total_credits), submitted_at=submitted_at,
                    notification_id=outcome.notification_id)))
            response = record_chat(db, user, term_id, state['request_key'], state['digest'], response)
            check_deadline(state)
            return {'result': response, 'tools': tools}
    except DBAPIError as error:
        if getattr(error.orig, 'sqlstate', None) not in ('55P03', '57014'):
            raise
        raise DomainError(503, 'ENROLLMENT_BUSY', say(language, 'busy'), {'language': language}) from None


def check_deadline(state):
    if state.get('deadline') is not None and time.monotonic() >= state['deadline']:
        raise TimeoutError


# 初選期間的加選 = 提交初選登記（待分發，名額等分發時才決定）。
def register_initial(state, db, term, st, section_id, tools):
    """During initial registration an add request submits a PENDING registration (seats come at allocation)."""
    user, term_id, language = state['user'], term.id, state['language']
    tools.append('register_initial')
    try:
        application = reg.apply(db, st.student_id, term_id, section_id, user['id'], channel=state['channel'],
                                extra=audit_extra(state))
    except DomainError as error:
        raise_localized(error, state, term_id, section_id, db, agent_trace(state, tools))
    submitted_at, total = reg.now(db), reg.enrolled_credits(db, st.student_id, term_id)
    response = jsonable_encoder(base_result(
        state, 'add_course', say(language, 'registered', label=section_label(application, language),
                                       place=section_place(application, language)),
        [section_source(term_id, {**application, 'id': section_id}, language), applications_link(term_id, language)],
        tools=tools, as_of=submitted_at, action=action_payload(
            application, language, status='PENDING', term_id=term_id, enrollment_id=None,
            application_id=application['application_id'], section_id=section_id, total_credits=str(total),
            submitted_at=submitted_at, notification_id=None)))
    return record_chat(db, user, term_id, state['request_key'], state['digest'], response)


# 初選期間取消一筆待分發登記，走和網頁相同的服務。
def cancel_registration(state, db, term, st, section_id, tools):
    """Cancel one PENDING initial registration through the shared service, then record the replay."""
    user, term_id, language = state['user'], term.id, state['language']
    tools.append('cancel_registration')
    try:
        application_id = reg.cancel_application(db, st.student_id, term_id, section_id, user['id'],
                                                channel=state['channel'], extra=audit_extra(state))
    except DomainError as error:
        raise_localized(error, state, term_id, section_id, db, agent_trace(state, tools))
    if application_id is None:
        # 列出候選後學生已在網頁取消這筆登記：不能回覆「已取消」。
        response = jsonable_encoder(base_result(state, 'clarify', say(language, 'not_pending'),
                                                [applications_link(term_id, language)], tools=tools, as_of=reg.now(db)))
        return record_chat(db, user, term_id, state['request_key'], state['digest'], response)
    [section] = reg.section_rows(db, [section_id])
    submitted_at, total = reg.now(db), reg.enrolled_credits(db, st.student_id, term_id)
    response = jsonable_encoder(base_result(
        state, 'drop_course', say(language, 'cancelled', label=section_label(section, language),
                                         place=section_place(section, language)),
        [section_source(term_id, section, language), applications_link(term_id, language)],
        tools=tools, as_of=submitted_at, action=action_payload(
            section, language, status='CANCELLED', term_id=term_id, enrollment_id=None,
            application_id=application_id, section_id=section_id, total_credits=str(total),
            submitted_at=submitted_at, notification_id=None)))
    return record_chat(db, user, term_id, state['request_key'], state['digest'], response)


# 指定的唯讀工具：以參數化 SELECT 查公開課程 View。
def query_public_courses(term_id, section_ids, weekday, has_seats, limit=20):
    """Designated read tool: parameterised SELECT on the public views with the read-only account."""
    sql = text('''
        SELECT c.section_id, c.code, c.title, c.section_no, c.school_code, c.school_name, c.department_name,
               c.credits, c.remaining, c.capacity, c.is_selectable
        FROM v_public_section_catalog c
        WHERE c.term_id = CAST(:term_id AS uuid)
          AND (CAST(:section_ids AS uuid[]) IS NULL OR c.section_id = ANY(CAST(:section_ids AS uuid[])))
          AND (CAST(:weekday AS integer) IS NULL OR EXISTS (
                SELECT 1 FROM v_public_section_meetings m WHERE m.section_id = c.section_id AND m.weekday = :weekday))
          AND (NOT :has_seats OR (c.is_selectable AND c.remaining > 0))
        ORDER BY c.code, c.section_no, c.section_id LIMIT :limit''')
    with public_engine().connect() as connection:
        rows = [dict(row) for row in connection.execute(sql, {
            'term_id': term_id, 'section_ids': section_ids, 'weekday': weekday, 'has_seats': has_seats,
            'limit': limit}).mappings()]
        meetings = {}
        if rows:
            for row in connection.execute(text('''
                    SELECT section_id, weekday, start_time, end_time FROM v_public_section_meetings
                    WHERE section_id = ANY(CAST(:ids AS uuid[])) ORDER BY weekday, start_time'''),
                    {'ids': [str(row['section_id']) for row in rows]}).mappings():
                meetings.setdefault(row['section_id'], []).append(dict(row))
    for row in rows:
        row['meetings'] = meetings.get(row['section_id'], [])
    return rows


# LangGraph 節點「read_tool」（唯讀工具）：資格檢查、我的課表、登記狀態、查課。
def read_tool(state):
    user, term_id, kind, language = state['user'], state['term_id'], state['reply'], state['language']
    tools = list(state['tools'])
    if term_id is None:
        return {'result': base_result(state, 'clarify', say(language, 'choose_term'), web_sources(None, language),
                                      tools=tools)}
    with SessionLocal() as db:
        term = reg.get_term(db, term_id)
        if state.get('initial_only') and kind in ('drop_check', 'eligibility'):
            status = reg.registration_status(db, term)
            if status['phase'] != 'INITIAL':
                tools.append('get_registration_status')
                cancelling = kind == 'drop_check'
                answer = say(language, 'initial_cancel_closed' if cancelling else 'initial_closed')
                link = applications_link(term_id, language) if cancelling else search_link(term_id, language)
                return {'result': base_result(state, 'student_query', answer, [link],
                                              tools=tools, as_of=status['as_of'], registration=status)}
        if kind == 'registration_status':
            tools.append('get_registration_status')
            status = reg.registration_status(db, term)
            names = {'INITIAL': i18n.pick(language, '初選', 'Initial registration'),
                     'ADD_DROP': i18n.pick(language, '加退選', 'Add/drop')}
            lines = [say(language, 'phase_line', term=i18n.term_name(term.code, language), phase=i18n.phase_name(status['phase'], language))] + [
                say(language, 'period_line', name=names[p['kind']], start=taipei(p['starts_at']), end=taipei(p['ends_at']))
                for p in status['periods']]
            return {'result': base_result(state, 'simple_chat', '\n'.join(lines), [search_link(term_id, language)], tools=tools,
                                          as_of=status['as_of'], registration=status)}
        if kind in ('my_timetable', 'no_change', 'drop_check'):
            tools.append('get_my_timetable')
            data = reg.get_timetable(db, user['student_id'], term_id)
            lines = [say(language, 'timetable_row', label=section_label(row, language),
                         credits=credits_text(row['credits']), meetings=i18n.meeting_text(row['meetings'], language))
                     for row in data['items']]
            pending = [say(language, 'pending_row', label=section_label(row, language)) for row in data['pending_items']]
            summary = say(language, 'total', total=credits_text(data['total_credits']),
                          limit=credits_text(data['credit_limit']))
            body = '\n'.join([say(language, 'timetable_head'), *(lines or [say(language, 'none')]), *pending, summary])
            if kind == 'no_change':
                body = say(language, 'no_change') + '\n' + body
            if kind == 'drop_check':
                phase = reg.phase(db, term)
                initial = phase == 'INITIAL'
                exact, partial = match_sections(db, term_id, state.get('course'), state.get('section'),
                                                enrolled_by=None if initial else user['student_id'],
                                                pending_by=user['student_id'] if initial else None)
                found = reg.section_rows(db, (exact or partial)[:1])
                if found:
                    values = {'label': section_label(found[0], language), 'code': found[0]['code'],
                              'no': found[0]['section_no']}
                if initial and found:
                    body = say(language, 'is_pending', **values) + '\n' + body
                elif initial:
                    body = say(language, 'not_pending') + '\n' + body
                elif not found:
                    body = say(language, 'not_in_timetable') + '\n' + body
                elif phase != 'ADD_DROP':
                    body = say(language, 'enrolled_closed', **values) + '\n' + body
                else:
                    body = say(language, 'can_drop', **values) + '\n' + body
            return {'result': base_result(state, 'student_query', body, [timetable_links(term_id, language)],
                                          tools=tools, as_of=data['as_of'])}
        if kind == 'eligibility':
            tools.append('check_eligibility')
            exact, partial = match_sections(db, term_id, state.get('course'), state.get('section'),
                                            school=roadmap.mentioned_school(state['message']))
            candidates = exact or partial
            if state.get('course') and state.get('section') and not candidates:
                exact, partial = match_sections(db, term_id, state['course'], None,
                                                school=roadmap.mentioned_school(state['message']))
                if exact or partial:
                    return {'result': base_result(state, 'clarify', say(language, 'section_unknown', no=state['section']),
                                                  [search_link(term_id, language)], tools=tools,
                                                  **choices_payload(db, term, exact or partial, None, language))}
            if state.get('course') is None or not candidates:
                return {'result': base_result(state, 'clarify', say(language, 'which_eligibility'), [search_link(term_id, language)],
                                              tools=tools)}
            if len(candidates) > 1 or state.get('section_unclear'):
                return {'result': base_result(state, 'clarify', say(language, 'eligibility_several'),
                                              [search_link(term_id, language)], tools=tools,
                                              **choices_payload(db, term, candidates, None, language))}
            check = reg.eligibility(db, user['student_id'], term_id, candidates[0])
            [section] = reg.section_rows(db, candidates)
            values = {'label': section_label(section, language), 'code': section['code'], 'no': section['section_no']}
            if check['eligible'] and check['phase'] == 'INITIAL':
                answer = say(language, 'eligible_initial', **values)
            elif check['eligible']:
                answer = say(language, 'eligible', **values)
            elif check['reason_code'] == 'REGISTRATION_CLOSED':
                answer = say(language, 'not_open', phase=i18n.phase_name(check['phase'], language))
            else:
                answer = say(language, 'not_now', phase=i18n.phase_name(check['phase'], language), reason=error_payload(
                    check['reason_code'], term_id, None, check['details'], db, language)['message'])
            return {'result': base_result(state, 'student_query', answer, [section_source(term_id, section, language)],
                                          tools=tools, as_of=check['as_of'])}
        # search_courses
        tools.append('query_public_courses')
        section_ids = None
        if state.get('course'):
            exact, partial = match_sections(db, term_id, state['course'], state.get('section'))
            ids = exact or partial
            if not ids:
                return {'result': base_result(state, 'sql_query', say(language, 'no_course_sections'),
                                              [search_link(term_id, language)], tools=tools)}
            section_ids = ids
        intent = state['intent']
        rows = [i18n.localize_row(row, language)
                for row in query_public_courses(term_id, section_ids, intent.weekday, intent.has_seats)]
        if not rows:
            answer = say(language, 'no_sections')
        else:
            answer = '\n'.join([say(language, 'found', count=len(rows)), *(
                say(language, 'search_row', code=row['code'], title=row['title'], no=row['section_no'],
                    school=row['school_name'], department=row['department_name'],
                    meetings=i18n.meeting_text(row['meetings'], language), remaining=row['remaining'],
                    capacity=row['capacity']) + ('' if row['is_selectable'] else say(language, 'search_closed'))
                for row in rows)])
        return {'result': base_result(state, 'sql_query', answer,
                                      [source(term_id, str(row['section_id']), f'{row["code"]} {row["section_no"]}')
                                       for row in rows] or [search_link(term_id, language)], tools=tools)}


# LangGraph 節點「reply」：不需要查資料庫的回覆（請說清楚、一次一門、隱私保護等）。
def reply(state):
    kind, term_id, language = state['reply'], state['term_id'], state['language']
    answers = {
        'privacy': ('student_query', say(language, 'privacy')),
        'confirm_explicit': ('clarify', say(language, 'confirm_explicit')),
        'one_at_a_time': ('clarify', say(language, 'one_at_a_time')),
        'which_course': ('clarify', say(language, 'which_course')),
        'rules': ('simple_chat', i18n.RULES_TEXT[language]),
        'greeting': ('simple_chat', say(language, 'hello') + i18n.HELP_TEXT[language]),
    }
    mode, answer = answers.get(kind, ('simple_chat', i18n.HELP_TEXT[language]))
    sources = ([source(title=i18n.pick(language, '選課規則', 'Registration rules'), url='/rules')] if kind == 'rules'
               else web_sources(term_id, language))
    return {'result': base_result(state, mode, answer, sources)}


# 依 decide 的結果決定下一個節點：write → registration_tool、read → read_tool、其他 → reply。
def route_after_decide(state):
    return {'write': 'registration_tool', 'read': 'read_tool'}.get(state['route'], 'reply')


# 建立選課 Agent 的 LangGraph：understand → decide →（寫入 / 唯讀 / 回覆）→ END
builder = StateGraph(AgentState)
builder.add_node('understand', understand)
builder.add_node('decide', decide)
builder.add_node('registration_tool', registration_tool)
builder.add_node('read_tool', read_tool)
builder.add_node('reply', reply)
builder.add_conditional_edges(START, lambda state: 'registration_tool' if state.get('choice_key') else 'understand',
                              ['registration_tool', 'understand'])
builder.add_edge('understand', 'decide')
builder.add_conditional_edges('decide', route_after_decide, ['registration_tool', 'read_tool', 'reply'])
for node in ('registration_tool', 'read_tool', 'reply'):
    builder.add_edge(node, END)
graph = builder.compile()


# 模型服務無法使用時回 503，並提醒學生「選課沒有被更改，可改用網頁」。
def unavailable(term_id, reason_code, language='en'):
    messages = i18n.UNAVAILABLE[language]
    return DomainError(503, 'CHAT_UNAVAILABLE', messages.get(reason_code, messages['CHAT_FAILED'])
                       + say(language, 'unavailable_tail'),
                       {'mode': 'unavailable', 'reason_code': reason_code, 'language': language,
                        'sources': web_sources(term_id, language)})


# 錯誤也用學生的語言：英文請求遇到服務層的中文訊息時換成英文說明，並在 details 標記語言。
def localized_error(error, language):
    details = {**(error.details or {}), 'language': language}
    message = error.message
    if language == 'en' and CJK.search(message or ''):
        message = ENGLISH_ERRORS.get(error.code, say('en', 'generic_error'))
    return DomainError(error.status, error.code, message, details)


# 選課 Agent 入口：建立狀態 → 執行 LangGraph（有逾時限制）→ 記錄日誌（不記錄學生訊息）→ 回傳結果。
async def handle(user, message, term_id, request_id, *, request_key=None, digest=None, selected_section=None, choice_key=None,
                 channel='CHAT_TEXT', deadline=None, language=None, command=None):
    language = language or i18n.language_of(message)
    begin = time.monotonic()
    state: AgentState = {'user': user, 'message': message, 'language': language, 'command': command,
                         'term_id': term_id, 'request_id': request_id, 'request_key': request_key, 'digest': digest,
                         'selected_section': selected_section, 'choice_key': choice_key,
                         'tools': [], 'channel': channel, 'deadline': deadline}
    record: dict[str, Any] = {'request_id': request_id, 'graph': GRAPH_NAME, 'model': model_label(),
                              'api_style': settings.llama_api_style, 'language': language}
    try:
        result = await asyncio.wait_for(graph.ainvoke(state), timeout=settings.llama_timeout_seconds + 10)
    except llama.LlamaError as error:
        log.warning(json.dumps({**record, 'mode': 'unavailable', 'reason_code': error.reason_code,
                                'elapsed_ms': round((time.monotonic() - begin) * 1000)}))
        raise unavailable(term_id, error.reason_code, language) from None
    except (TimeoutError, asyncio.TimeoutError):
        log.warning(json.dumps({**record, 'mode': 'unavailable', 'reason_code': 'LLAMA_TIMEOUT'}))
        raise unavailable(term_id, 'LLAMA_TIMEOUT', language) from None
    except DomainError as error:
        agent = (error.details or {}).get('agent') or {}
        log.info(json.dumps({**record, 'mode': 'rejected', 'code': error.code, 'tools': agent.get('tools'),
                             'llm': {key: value for key, value in (agent.get('llm') or {}).items() if key != 'output'},
                             'elapsed_ms': round((time.monotonic() - begin) * 1000)}))
        raise localized_error(error, language) from None
    output = result['result']
    agent = output.get('agent', {})
    evidence = {key: value for key, value in (agent.get('llm') or {}).items() if key != 'output'}
    log.info(json.dumps({**record, 'mode': output['mode'], 'intent': agent.get('intent'),
                         'route': result.get('route'), 'tools': agent.get('tools', []), 'llm': evidence,
                         'elapsed_ms': round((time.monotonic() - begin) * 1000)}))
    return output
