"""Reply language: detect Chinese or English and show catalog names in that language.

The assistant answers in the student's language. Course titles, schools and departments are
stored in Chinese; English replies use the English names kept in core/catalog_data.py, so an
English answer never mixes in Chinese catalog text (and a Chinese answer never shows English
phase codes such as INITIAL).
"""
# 【檔案用途】中英文共用的文字與名稱：判斷訊息語言、選課規則與錯誤說明、課名／學校／系所的英文名稱。
# 【對應老師需求】T-01 英文自然語言加退選；中文提供相同功能，回覆不混用兩種語言。
# 【呼叫者】agent/registration_agent.py（選課 Agent）、agent/chat.py（查詢助理）、api/chat.py

import re
from unicodedata import normalize

from ..core.catalog_data import ADDITIONAL_TOPICS, ENGLISH_ALIASES, SCHOOLS
from ..services.registration import REASONS as CHINESE_SERVICE_REASONS
from .roadmap_data import TRACKS

# ---- language detection ------------------------------------------------------------------------
CJK = re.compile(r'[　-〿㐀-䶿一-鿿豈-﫿＀-￯]')
# 只有縮寫或課號（例如 RF、CS101）不算英文句子，沿用中文回答。
ENGLISH_WORD = re.compile(r'(?<![A-Za-z])(?=[A-Za-z]*[a-z])[A-Za-z]{2,}(?![A-Za-z])')


# 判斷是否為英文訊息：以英文請求開頭（可夾中文課名），或不含中日韓文字且至少有一個英文單字。
def is_english(message):
    message = normalize('NFKC', message)
    return bool(re.match(r'\s*(?:please|add|drop|cancel|enroll|register|remove|can|could|would|show|'
                         r'find|list|what|which|when|how|recommend|suggest|i|my)\b', message, re.I)
                or (not CJK.search(message) and ENGLISH_WORD.search(message)))


# 訊息語言：'en' 或 'zh'。
def language_of(message):
    return 'en' if is_english(message) else 'zh'


# 依語言二選一。
def pick(language, zh, en):
    return en if language == 'en' else zh


# ---- shared texts --------------------------------------------------------------------------------
# 選課規則失敗原因（服務層的中文訊息＋英文對照）。
REASONS = {
    'zh': {
        **CHINESE_SERVICE_REASONS,
        'ENROLLMENT_NOT_FOUND': '這個班別不在你目前的正式課表中。',
        'SECTION_NOT_FOUND': '本學期沒有開設這個班別。',
    },
    'en': {
        'SECTION_UNAVAILABLE': 'This section is not open for registration.',
        'ALREADY_ENROLLED': 'You are already enrolled in this course (a different section of the same course counts).',
        'PREREQUISITE_MISSING': 'You have not passed every prerequisite course in an earlier term.',
        'TIME_CONFLICT': 'This section overlaps with a class in your timetable or another pending registration.',
        'CREDIT_LIMIT_EXCEEDED': 'Adding it would exceed your credit limit for this term (at most 18 credits).',
        'SECTION_FULL': 'This section has no seats left.',
        'APPLICATION_LIMIT_REACHED': 'Initial registration for this section has reached its limit. '
                                     'Register for another section, or add it during add/drop.',
        'REGISTRATION_CLOSED': 'Add/drop is not open for this term right now.',
        'ENROLLMENT_NOT_FOUND': 'That section is not in your current timetable.',
        'APPLICATION_EXISTS': 'You already have a pending initial registration for another section of this course. '
                              'Cancel that one first.',
        'SECTION_NOT_FOUND': 'That section is not offered in this term.',
    },
}

# 語言模型無法使用時的說明（reason_code → 文字）。
UNAVAILABLE = {
    'zh': {
        'LLAMA_NOT_CONFIGURED': '選課助理尚未啟用：管理員尚未設定本機語言模型（LLAMA_BASE_URL）。',
        'LLAMA_UNREACHABLE': '選課助理連不到本機語言模型服務，請聯絡管理員檢查 Ollama 與網路設定。',
        'LLAMA_TIMEOUT': '選課助理連線逾時，請稍後重試。',
        'LLAMA_MODEL_UNAVAILABLE': '本機語言模型服務上沒有設定的模型，請聯絡管理員。',
        'LLAMA_AUTH_FAILED': '本機語言模型服務拒絕存取，請聯絡管理員檢查設定。',
        'LLAMA_RATE_LIMITED': '本機語言模型服務忙碌中，請稍後再試。',
        'LLAMA_UNAVAILABLE': '本機語言模型服務暫時無法完成請求，請稍後再試。',
        'LLAMA_INVALID_OUTPUT': '本機語言模型回傳的查詢計畫無法使用，請換個說法再試。',
        'CHAT_FAILED': '選課助理暫時無法使用。',
    },
    'en': {
        'LLAMA_NOT_CONFIGURED': 'The assistant is not set up yet (no Llama 3.2 3B endpoint is configured).',
        'LLAMA_TIMEOUT': 'The Llama 3.2 3B model did not answer in time.',
        'LLAMA_UNREACHABLE': 'The Llama 3.2 3B model server cannot be reached.',
        'LLAMA_UNAVAILABLE': 'The Llama 3.2 3B model service is unavailable.',
        'LLAMA_MODEL_UNAVAILABLE': 'The configured Llama model is not available on the model server.',
        'LLAMA_AUTH_FAILED': 'The model server rejected the assistant credentials.',
        'LLAMA_RATE_LIMITED': 'The model server is busy. Please retry shortly.',
        'LLAMA_INVALID_OUTPUT': 'The language model returned an answer the assistant could not verify.',
        'CHAT_FAILED': 'The assistant is unavailable.',
    },
}

RULES_TEXT = {
    'zh': ('初選登記是待分發，並不代表立即選上。初選截止後，管理員依固定種子的 SHA-256 順序分發並公布。'
           '錄取依序檢查班別開放、同課重複、先修通過、衝堂、學分上限（每學期最多 18 學分）與名額。'
           '相鄰時段不算衝堂。即時加退選只在開放期間受理。助理可用中文或英文一次加選或退選一門課，'
           '例如「我要加選 CS101 A 班」或 “Please drop CS101 A.”；初選期間可登記或取消登記，也可到我的課表退選。'),
    'en': ('Registration rules: each term allows at most 18 credits (a lower personal limit also applies). '
           'Sections whose meeting times overlap cannot both be taken, but back-to-back classes are fine. '
           'Prerequisites must be passed in an earlier term and you can hold one section per course. '
           'During initial registration you can register or cancel a pending application. '
           'Seats are assigned at allocation, so a pending application does not guarantee enrollment. '
           'During add/drop you can add a section with seats or drop an enrolled section. '
           'The web page and both languages apply the same checks.'),
}

HELP_TEXT = {
    'zh': ('我可以一次幫你加選或退選一門課（初選期間是登記或取消登記）、檢查你能不能修某一班、'
           '查看課表、查詢班別與選課日期。例如「我要加選 CS101 A 班」或「幫我退選 CS101 A 班」。'),
    'en': ('I can add or drop one course at a time during add/drop, cancel one initial registration during '
           'initial registration, check whether you can take a section, '
           'show your timetable, list sections and tell you the registration dates. '
           'For example: "Please enroll me in CS101, section A." or "Drop CS101 A."'),
}

# 選課階段名稱（回覆裡不直接顯示 INITIAL 這類代碼）。
PHASES = {
    'zh': {'UPCOMING': '尚未開始', 'INITIAL': '初選登記', 'AWAITING_ALLOCATION': '初選截止，等待分發',
           'RESULTS': '分發結果已公布', 'ADD_DROP': '加退選', 'CLOSED': '本學期選課已結束'},
    'en': {'UPCOMING': 'not started', 'INITIAL': 'initial registration', 'AWAITING_ALLOCATION': 'awaiting allocation',
           'RESULTS': 'allocation results published', 'ADD_DROP': 'add/drop', 'CLOSED': 'closed'},
}
DAYS = {'zh': ('星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'),
        'en': ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')}


# 選課階段的顯示名稱。
def phase_name(phase, language):
    return PHASES[language].get(phase, phase)


# 學期名稱：示範資料的學期名稱是「115-1 示範學期」這類中文說明；英文回覆只用前面的學期代碼「115-1」。
def term_name(code, language):
    if language != 'en' or not CJK.search(code or ''):
        return code
    head = code.split()[0] if code.split() else code
    return head if not CJK.search(head) else code


# 上課時間文字，例如「星期一 09:00-10:30」或 "Mon 09:00-10:30"。
def meeting_text(meetings, language):
    days = DAYS[language]
    text = (', ' if language == 'en' else '、').join(
        f'{days[m["weekday"] - 1]} {m["start_time"]:%H:%M}-{m["end_time"]:%H:%M}' for m in meetings)
    return text or pick(language, '上課時間尚未安排', 'time to be announced')


# ---- catalog names in the reply language -------------------------------------------------------
ENGLISH_SCHOOLS = {code: next(name for name in names if re.fullmatch(r'[A-Za-z ]{8,}', name))
                   for code, names in SCHOOLS.items()}
FIELDS = (('資訊工程', 'Computer Science and Information Engineering'), ('電機工程', 'Electrical Engineering'),
          ('電子工程', 'Electronics Engineering'), ('電信工程', 'Communication Engineering'))
TRACKS_EN = {
    'embedded_systems': 'Embedded Systems', 'memory_systems': 'Computer Architecture and Memory Systems',
    'edge_ai': 'Edge AI and Model Deployment', 'llm': 'Large Language Models',
    'ai_agent': 'AI Agents and Tool Calling', 'ml_vision': 'Machine Learning and Computer Vision',
    'data_systems': 'Databases and Distributed Systems', 'digital_ic': 'Digital IC and VLSI',
    'analog_ic': 'Analog and Mixed-Signal IC', 'semiconductor_process': 'Semiconductor Devices and Processes',
    'photonics': 'Photonics and Optoelectronic Devices', 'communications': 'Communication Systems',
    'rf_microwave': 'RF and Microwave Circuits', 'signal_sensing': 'Signal Processing and Smart Sensing',
    'control_robotics': 'Control and Robotics', 'power_electronics': 'Power Electronics and Energy Systems',
}


# 課名：英文回覆用英文課名（core/catalog_data.py 的 ENGLISH_ALIASES 第一個），中文回覆用原課名。
def course_title(code, title, language):
    if language == 'en':
        names = ENGLISH_ALIASES.get(code)
        if names:
            return names[0]
    return title


# 學校名稱：英文回覆用英文校名。
def school_name(code, name, language):
    return ENGLISH_SCHOOLS.get(code, name) if language == 'en' else name


# 系所名稱：英文回覆把「電子工程系」「資訊工程學研究所」等換成英文。
def department_name(name, language):
    if language != 'en' or not name:
        return name
    field = next((english for chinese, english in FIELDS if chinese in name), None)
    if field is None:
        return name
    if '研究所' in name:
        return f'Graduate Institute of {field}'
    if '碩士班' in name:
        return f"Department of {field} (Master's Program)"
    return f'Department of {field}'


# 教師名稱：示範資料的「國立臺灣大學 - 示範教師」「示範授課教師 01」在英文回覆中翻成英文，真實姓名不變。
def instructor_name(name, language):
    if language != 'en' or not name:
        return name
    for code, names in SCHOOLS.items():
        name = name.replace(names[0], ENGLISH_SCHOOLS[code])
    return name.replace('示範授課教師', 'Demo instructor').replace('示範教師', 'demo instructor')


# 研究方向名稱。
def track_title(code, title, language):
    return TRACKS_EN.get(code, title) if language == 'en' else title


# 把一列班別資料（code、title、school_code、school_name、department_name…）換成回覆語言的名稱。
def localize_row(row, language, *, title_key='title', code_key='code'):
    if language != 'en':
        return row
    row = dict(row)
    if title_key in row and code_key in row:
        row[title_key] = course_title(row[code_key], row[title_key], language)
    if 'school_name' in row:
        row['school_name'] = school_name(row.get('school_code'), row['school_name'], language)
    if 'department_name' in row:
        row['department_name'] = department_name(row['department_name'], language)
    if 'instructor_name' in row:
        row['instructor_name'] = instructor_name(row['instructor_name'], language)
    return row


# 班別資料連同先修課名一起換成回覆語言（推薦候選、試排基準的正式課表與待分發登記）。
def localize_section(row, language, *, title_key='title', code_key='code'):
    if language != 'en':
        return row
    row = localize_row(row, language, title_key=title_key, code_key=code_key)
    if row.get('prerequisites'):
        row['prerequisites'] = [{**item, 'title': course_title(item['code'], item['title'], language)}
                                for item in row['prerequisites']]
    return row


# ---- recommendations -------------------------------------------------------------------------------
TOPICS_EN = {
    **{track.title: TRACKS_EN[code] for code, track in TRACKS.items()},
    '大語言模型': 'Large Language Models',
    **{ADDITIONAL_TOPICS[code]: english for code, english in (
        ('nlp', 'Natural Language Processing'), ('deep_learning', 'Deep Learning'),
        ('retrieval', 'Information Retrieval'), ('ml_systems', 'Machine Learning Systems'))},
}


# 主題標籤或推薦主題：英文回覆用英文名稱；系所名稱換成英文系所；學生自己輸入的字保持原樣。
def topic_label(label, language):
    if language != 'en' or not label:
        return label
    return TOPICS_EN.get(label) or department_name(label, language)


# 推薦結果的主題、候選班別與試排基準換成回覆語言（研究路徑由 roadmap.build_roadmap 依語言產生）。
def localize_recommendation(result, language):
    if language != 'en':
        return result
    result = {**result, 'topic': topic_label(result['topic'], language),
              'candidates': [localize_section(row, language, title_key='course_title', code_key='course_code')
                             for row in result['candidates']]}
    if result.get('baseline'):
        result['baseline'] = {**result['baseline'], **{
            key: [localize_section(row, language) for row in result['baseline'][key]] for key in ('enrolled', 'pending')}}
    return result
