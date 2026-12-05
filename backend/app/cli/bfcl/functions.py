"""BFCL-style function documents for CourseFlow's agent tools, the demo catalog the test set is
built from, and the mappings between the agents' structured outputs and function calls.

The function documents follow BFCL's JSON format ("type": "dict" parameters). Each one mirrors a
tool the agents really call: add_course / drop_course (registration_tool), check_eligibility,
get_my_timetable, search_courses (query_public_courses), get_registration_status, the rules reply
and the Chinese assistant's recommendation.
"""
# 【檔案用途】BFCL 格式的函式文件（對應 Agent 真正使用的工具）、示範課庫，
#   以及「Agent 結構化輸出 ↔ 函式呼叫」的轉換。

from ...core.catalog_data import ENGLISH_ALIASES

FUNCTIONS = {
    'add_course': {
        'name': 'add_course',
        'description': 'Enroll the signed-in student in one course section now (add/drop period). Call it only when '
                       'the student directly asks to add a course for themself.',
        'parameters': {'type': 'dict', 'properties': {
            'course': {'type': 'string', 'description': 'Course code such as CS101, or the course name as written.'},
            'section': {'type': 'string', 'description': 'Section label such as A or B. Omit it unless the student '
                                                         'states the section.'}},
            'required': ['course']},
    },
    'drop_course': {
        'name': 'drop_course',
        'description': 'Drop one of the signed-in student\'s enrolled courses now. Call it only when the student '
                       'directly asks to drop or withdraw from a course themself.',
        'parameters': {'type': 'dict', 'properties': {
            'course': {'type': 'string', 'description': 'Course code such as CS101, or the course name as written.'},
            'section': {'type': 'string', 'description': 'Section label. Omit it unless the student states it.'}},
            'required': ['course']},
    },
    'check_eligibility': {
        'name': 'check_eligibility',
        'description': 'Check whether the signed-in student may take or add a course (prerequisites, conflicts, '
                       'credits, seats). It does not enroll the student.',
        'parameters': {'type': 'dict', 'properties': {
            'course': {'type': 'string', 'description': 'Course code or course name as written by the student.'}},
            'required': ['course']},
    },
    'get_my_timetable': {
        'name': 'get_my_timetable',
        'description': 'Return the signed-in student\'s own timetable, enrolled courses and total credits.',
        'parameters': {'type': 'dict', 'properties': {}, 'required': []},
    },
    'search_courses': {
        'name': 'search_courses',
        'description': 'Search the public course sections of the current term.',
        'parameters': {'type': 'dict', 'properties': {
            'course': {'type': 'string', 'description': 'Course code or course name, only if the student names one.'},
            'department': {'type': 'string', 'description': 'Department name, only if the student names one.'},
            'weekday': {'type': 'integer', 'description': 'Day of the week, 1 = Monday ... 7 = Sunday, only if named.'},
            'has_seats': {'type': 'boolean', 'description': 'True to list only sections with open seats.'}},
            'required': []},
    },
    'get_registration_status': {
        'name': 'get_registration_status',
        'description': 'Return the current registration phase and the add/drop and initial registration dates.',
        'parameters': {'type': 'dict', 'properties': {}, 'required': []},
    },
    'get_registration_rules': {
        'name': 'get_registration_rules',
        'description': 'Explain the registration rules: the 18-credit limit, time conflicts, prerequisites and '
                       'how allocation works.',
        'parameters': {'type': 'dict', 'properties': {}, 'required': []},
    },
    'recommend_courses': {
        'name': 'recommend_courses',
        'description': 'Recommend this term\'s courses for a research topic or field the student names.',
        'parameters': {'type': 'dict', 'properties': {
            'topic': {'type': 'string', 'description': 'Research topic or field as written by the student.'},
            'count': {'type': 'integer', 'description': 'How many courses, 1-5, only if the student says.'}},
            'required': ['topic']},
    },
}

# The 115-1 demo term (seed.py, add-drop scenario): code -> title, department, sections and meetings.
CATALOG = {
    'CS101': ('程式設計', '資訊工程系', {'A': ((1, '09:00', '10:30'), (3, '09:00', '10:30')), 'B': ((2, '09:00', '12:00'),)}),
    'CS201': ('資料結構', '資訊工程系', {'A': ((1, '10:30', '12:00'), (3, '10:30', '12:00'))}),
    'CS301': ('資料庫設計', '資訊工程系', {'A': ((2, '13:00', '15:00'), (4, '13:00', '14:00'))}),
    'CS302': ('作業系統', '資訊工程系', {'A': ((1, '09:30', '12:30'),)}),
    'CS303': ('計算機網路', '資訊工程系', {'A': ((5, '09:00', '12:00'),)}),
    'CS304': ('軟體工程', '資訊工程系', {'A': ((4, '15:00', '18:00'),)}),
    'CS399': ('人工智慧專題', '資訊工程系', {'A': ((6, '09:00', '12:00'),)}),
    'EE101': ('電路學', '電子工程系', {'A': ((2, '09:00', '12:00'),)}),
    'EE201': ('電子學', '電子工程系', {'A': ((3, '13:00', '16:00'),)}),
    'EE301': ('數位邏輯設計', '電子工程系', {'A': ((2, '15:00', '18:00'),)}),
    'EE302': ('訊號與系統', '電子工程系', {'A': ((5, '13:00', '16:00'),)}),
}
# Courses students can add (CS399 is listed but not open for registration).
OPEN = tuple(code for code in CATALOG if code != 'CS399')
FIFTEEN_CREDITS = (('CS201', 'A'), ('CS301', 'A'), ('EE101', 'A'), ('EE301', 'A'), ('EE302', 'A'))
WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
CHINESE_WEEKDAYS = ('一', '二', '三', '四', '五', '六', '日')


# 課程的英文名稱。
def english_names(code):
    return ENGLISH_ALIASES.get(code, ())


# 課程所有可接受的名稱：課號、中文課名、英文名稱。
def course_names(code):
    """Every acceptable way to name a course: code, Chinese title and English names."""
    return [code, CATALOG[code][0], *english_names(code)]


# 課程的所有班別。
def sections_of(code):
    return list(CATALOG[code][2])


# ---- structured outputs -> function calls ------------------------------------------------------
INTENT_FUNCTION = {'add_course': 'add_course', 'drop_course': 'drop_course', 'check_eligibility': 'check_eligibility',
                   'my_timetable': 'get_my_timetable', 'search_courses': 'search_courses',
                   'registration_status': 'get_registration_status', 'rules': 'get_registration_rules'}
PLAN_FUNCTION = {'courses': 'search_courses', 'eligibility': 'check_eligibility', 'timetable': 'get_my_timetable',
                 'my_selections': 'get_my_timetable', 'status': 'get_registration_status',
                 'rules': 'get_registration_rules', 'recommend': 'recommend_courses'}


# 英文 Agent 的意圖 JSON → 函式呼叫（不需要動作時回 None）。
def intent_call(raw):
    """The English agent's intent JSON as a function call, or None when it asks for no action.

    Negated, third-party and non-explicit write intents are not calls: the student did not ask
    for the change, so a correct model output leads to no write (BFCL irrelevance).
    """
    if not isinstance(raw, dict):
        return None
    function = INTENT_FUNCTION.get(raw.get('intent'))
    if function is None or raw.get('negated') is True or raw.get('other_person') is True:
        return None
    if function in ('add_course', 'drop_course') and raw.get('explicit_request') is not True:
        return None
    args = {}
    if function in ('add_course', 'drop_course', 'check_eligibility', 'search_courses') and raw.get('course'):
        args['course'] = raw['course']
    if function in ('add_course', 'drop_course') and raw.get('section'):
        args['section'] = raw['section']
    if function == 'search_courses':
        if raw.get('weekday') is not None:
            args['weekday'] = raw['weekday']
        if raw.get('has_seats') is True:
            args['has_seats'] = True
    return {function: args}


# 中文助理的查詢計畫 → 函式呼叫（問候、隱私、請說清楚時回 None）。
def plan_call(raw):
    """The Chinese planner's plan as a function call, or None for greetings, privacy and clarify."""
    if not isinstance(raw, dict):
        return None
    function = PLAN_FUNCTION.get(raw.get('tool'))
    if function is None:
        return None
    args = {}
    if function in ('search_courses', 'check_eligibility') and raw.get('keyword'):
        args['course'] = raw['keyword']
    if function == 'search_courses':
        if raw.get('department'):
            args['department'] = raw['department']
        if raw.get('weekday') is not None:
            args['weekday'] = raw['weekday']
        if raw.get('has_seats') is True:
            args['has_seats'] = True
    if function == 'recommend_courses':
        if raw.get('topic'):
            args['topic'] = raw['topic']
        if raw.get('target_count') not in (None, 3):
            args['count'] = raw['target_count']
    return {function: args}
