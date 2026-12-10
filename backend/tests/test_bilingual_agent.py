"""Chinese and English share one registration agent and answer in one language.

The registration agent runs with the deterministic CHAT_STUB intent parser here; the same
LangGraph guards, tools and transactions run as with Llama 3.2 3B.
"""
# 【測試內容】中英文功能一致：中文自然語言加退選走同一個 LangGraph 選課 Agent 與相同把關；
#   回覆只用一種語言（英文回覆用英文課名、學校與系所，中文回覆不顯示 INITIAL 這類代碼）。

import json
import re
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.agent import chat as chat_agent, i18n, registration_agent, voice
from app.cli.seed import seed_section, seed_university_catalog, uid
from app.core.auth import hash_password
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.models import AuditEvent, Course, Enrollment, Section, Term
from app.llm import llama
from app.services import registration
from conftest import FIXED, signin

MAIN = uid('term/main')
INITIAL = uid('term/initial')
CATALOG = uid('term/university-catalog')
CJK = re.compile(r'[一-鿿]')


def sec(code, number='A', slug='main'):
    return uid(f'section/{slug}/{code}/{number}')


def chat(client, message, *, term=MAIN, key='auto', section_id=None, choice_key=None):
    headers = {} if key is None else {'Idempotency-Key': str(uuid4()) if key == 'auto' else key}
    body = {'message': message, 'term_id': term, **({'section_id': section_id} if section_id else {})}
    if choice_key:
        body['choice_key'] = choice_key
    return client.post('/api/v1/chat', json=body, headers=headers)


def writes():
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(AuditEvent))


@pytest.fixture
def catalog_term(fresh_db):
    with SessionLocal.begin() as db:
        seed_university_catalog(db, FIXED, db.get(Term, uid('term/history')), hash_password('Demo123!'),
                                separate_term=True)


def test_chinese_free_form_requests_use_the_same_agent_and_guards(client):
    signin(client)
    before = writes()
    eligibility = chat(client, '我可以加選 CS101 A 班嗎？').json()
    assert eligibility['mode'] == 'student_query' and eligibility['answer'].startswith('可以。')
    assert eligibility['language'] == 'zh' and 'check_eligibility' in eligibility['agent']['tools']
    assert chat(client, '不要退選 CS101').json()['answer'].startswith('好的，我沒有變更')
    for message in ('幫我朋友加選 CS101 A 班', '幫同學退選 CS201'):
        assert '只能處理你本人' in chat(client, message).json()['answer']
    assert chat(client, '如果 CS101 A 班還有名額就幫我加選').json()['mode'] == 'clarify'
    assert registration_agent.analyze('如果可以的話請幫我加選 CS101 A 班', 'zh').conditional is False
    assert chat(client, '我要加選 CS101 A 班，然後退選 CS201').json()['answer'].startswith('我一次只能')
    assert chat(client, '「我要加選 CS101 A 班」').json()['mode'] == 'clarify'
    sections = chat(client, '幫我把程式設計加進課表').json()
    assert sections['mode'] == 'clarify' and {c['section_no'] for c in sections['choices']} == {'A', 'B'}
    assert writes() == before

    # A free-form sentence (not a fixed command) goes through the model step, then the same tools.
    added = chat(client, '幫我把 CS101 A 班加進課表').json()
    assert added['mode'] == 'add_course' and added['language'] == 'zh'
    assert added['agent']['graph'] == 'registration_agent' and 'stub.parse_intent' in added['agent']['tools']
    # Three schools offer courses with the same name, so the reply names the school and department too.
    assert added['answer'].startswith('已加選 ') and ' 的 CS101 程式設計 A 班（' in added['answer']
    # 「可以幫我…嗎」 is a polite request, like "Can you drop …?" in English.
    dropped = chat(client, '可以幫我退掉 CS101 嗎？').json()
    assert dropped['mode'] == 'drop_course' and dropped['action']['status'] == 'DROPPED'
    with SessionLocal() as db:
        audit = db.scalars(select(AuditEvent).where(AuditEvent.action == 'DROPPED')).one()
        assert audit.payload['agent'] == 'registration_agent' and audit.payload['language'] == 'zh'


def test_complete_chinese_commands_skip_the_model_in_the_same_graph(client):
    signin(client)
    data = chat(client, '我要加選 CS101 A 班').json()
    assert data['mode'] == 'add_course' and data['agent']['tools'][0] == 'rules.parse_command'
    assert data['agent']['llm'] == {'local_rules': True, 'output': data['agent']['llm']['output']}
    assert data['agent']['graph'] == 'registration_agent'


def test_english_conflict_names_the_other_course_in_english(client, catalog_term):
    """The bug report: an English reply listed 射頻與微波積體電路 and other Chinese text."""
    signin(client)
    # NTNU-EE-005 A and NTUST-CS-003 A both meet on Monday 09:00-12:00.
    assert client.post(f'/api/v1/me/terms/{CATALOG}/enrollments',
                       json={'section_id': sec('NTNU-EE-005', slug='university-catalog')},
                       headers={'Idempotency-Key': 'web-rf'}).status_code == 201
    english = chat(client, 'Please enroll me in NTUST-CS-003, section A.', term=CATALOG).json()
    assert english['code'] == 'TIME_CONFLICT' and english['details']['language'] == 'en'
    assert 'RF and Microwave Integrated Circuits' in english['message'] and not CJK.search(english['message'])
    assert all(not CJK.search(row['title']) for row in english['details']['conflicting_sections'])
    assert all(not CJK.search(source['title']) for source in english['details']['sources'])
    chinese = chat(client, '我要加選 NTUST-CS-003 A 班', term=CATALOG).json()
    assert chinese['code'] == 'TIME_CONFLICT' and chinese['details']['language'] == 'zh'
    assert '衝堂的班別：NTNU-EE-005 射頻與微波積體電路 A 班' in chinese['message']


def test_english_choices_actions_and_queries_use_english_names(client, catalog_term):
    signin(client)
    listed = chat(client, 'Please enroll me in Advanced Computer Architecture.', term=CATALOG).json()
    assert listed['mode'] == 'clarify' and len(listed['choices']) == 3
    for choice in listed['choices']:
        names = (choice['title'], choice['school_name'], choice['department_name'], choice['instructor_name'])
        assert not any(CJK.search(name) for name in names), names
    added = chat(client, 'Please enroll me in Advanced Computer Architecture.', term=CATALOG,
                 section_id=sec('NTNU-CS-002', slug='university-catalog'), choice_key=listed['choice_key']).json()
    assert added['action']['course_title'] == 'Advanced Computer Architecture'
    assert added['answer'].startswith('Done. You are now enrolled in NTNU-CS-002 Advanced Computer Architecture, '
                                      'section A at National Taiwan Normal University, Department of')
    assert added['action']['school_name'] == 'National Taiwan Normal University'
    assert not CJK.search(added['answer']) and not CJK.search(json.dumps(added['sources'], ensure_ascii=False))
    timetable = chat(client, 'Show my timetable.', term=CATALOG).json()
    assert 'NTNU-CS-002 Advanced Computer Architecture' in timetable['answer']
    assert not CJK.search(timetable['answer'])
    search = chat(client, 'Which courses on Monday still have seats?', term=CATALOG).json()
    assert search['language'] == 'en' and not CJK.search(search['answer'])


def test_chinese_replies_name_phases_in_chinese(client):
    signin(client)
    status = chat(client, '加退選什麼時候截止？', key=None).json()
    assert '加退選' in status['answer'] and 'ADD_DROP' not in status['answer']
    assert i18n.phase_name('INITIAL', 'zh') == '初選登記' and i18n.phase_name('INITIAL', 'en') == 'initial registration'


def test_display_names_follow_the_reply_language():
    assert i18n.course_title('NTNU-EE-005', '射頻與微波積體電路', 'en') == 'RF and Microwave Integrated Circuits'
    assert i18n.course_title('NTNU-EE-005', '射頻與微波積體電路', 'zh') == '射頻與微波積體電路'
    assert i18n.department_name('資訊工程學研究所', 'en') == 'Graduate Institute of Computer Science and Information Engineering'
    assert i18n.department_name('電子工程系', 'en') == 'Department of Electronics Engineering'
    assert i18n.instructor_name('國立臺灣大學 - 示範教師', 'en') == 'National Taiwan University - demo instructor'
    assert i18n.track_title('rf_microwave', '射頻與微波電路', 'en') == 'RF and Microwave Circuits'
    assert i18n.language_of('Please drop CS101 A.') == 'en' and i18n.language_of('我要退選 CS101 A 班') == 'zh'


def texts(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from texts(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from texts(item)
    elif isinstance(value, str):
        yield value


def test_english_recommendations_and_study_paths_use_english(client, catalog_term):
    signin(client)
    for message, term in (('Recommend courses for large language models.', MAIN),
                          ('Build a trial schedule of two Edge AI courses.', MAIN),
                          ('Show the study path for rf_microwave.', MAIN),
                          ('Recommend courses about photonics.', MAIN),
                          ('Recommend courses about computer architecture.', CATALOG)):
        data = chat(client, message, term=term).json()
        assert data['mode'] == 'recommendation' and data['language'] == 'en', message
        leaked = [text for text in texts(data['recommendation']) if CJK.search(text)]
        assert not leaked and not CJK.search(data['answer']), (message, leaked[:3])
    roadmap = data['recommendation']['roadmap']
    assert roadmap['title'] == 'Computer Architecture and Memory Systems'
    assert roadmap['stages'][2]['milestone']['metrics'][0] == 'Cache hit rate'

    chinese = chat(client, '我想做 RF，這學期先修什麼？').json()
    assert chinese['language'] == 'zh' and chinese['recommendation']['roadmap']['title'] == '射頻與微波電路'
    assert chinese['recommendation']['roadmap']['stages'][0]['goals'][0] == '掌握電路、電磁學與傳輸線'


ENGLISH_MESSAGES = (
    'Please enroll me in NTNU-EE-005, section A.', 'Please enroll me in Programming.', 'Can I take CS101 A?',
    'Please drop CS999.', 'What are the registration rules?', 'When does add/drop end?', 'Show my timetable.',
    'Show my pending registrations.', 'hello', 'Please enroll my friend in CS101 A.',
    'Please enroll me in CS101 A and drop CS201.', 'Do not drop CS101.', 'If CS101 A has seats, add it.',
    'Which sections of CS101 are open?', 'Recommend courses for large language models.',
    'Please enroll me in CS101, section A.', 'Please enroll me in CS101, section B.', 'Please drop CS101, section A.',
)


def test_every_english_reply_is_entirely_english(client):
    """Answers, sources, choices, errors and details: no Chinese anywhere in an English reply."""
    signin(client)
    for message in ENGLISH_MESSAGES:
        response = chat(client, message)
        body = json.dumps(response.json(), ensure_ascii=False)
        assert not CJK.search(body), (message, response.status_code, CJK.search(body) and
                                      body[max(0, CJK.search(body).start() - 80):CJK.search(body).start() + 40])


# ---- follow-up review: requests that must not change the timetable, the trial schedule, privacy -----------
def enrolled(term=MAIN):
    with SessionLocal() as db:
        return set(db.scalars(select(Enrollment.section_id).where(
            Enrollment.student_id == uid('student/student01'), Enrollment.term_id == term,
            Enrollment.status == 'ENROLLED')))


def test_requests_that_name_initial_registration_never_change_the_add_drop_timetable(client):
    """Review: during add/drop, "register me for initial registration" added the course and
    "cancel my initial registration" dropped an enrolled course."""
    signin(client)
    assert chat(client, 'Please enroll me in CS101, section A.').json()['mode'] == 'add_course'
    before = writes()
    for message in ('Please cancel my registration for CS101 section A.',
                    'Please cancel my CS101 section A registration.', 'Please withdraw my CS101 A application.',
                    'Please drop CS101 A, 取消初選登記。',
                    'Please cancel my initial registration for CS101, section A.', '幫我取消初選登記 CS101 A 班',
                    '幫我取消 CS101 A 班',
                    '請取消登記 CS101 A班', '可以幫我把 CS101 A 班的初選登記取消嗎？',
                    'Please register me for CS201, section A in initial registration.', '我要登記初選 CS201 A 班',
                    '幫我把 CS201 A 班登記初選'):
        response = chat(client, message)
        assert response.status_code == 409 and response.json()['code'] == 'REGISTRATION_CLOSED', (message, response.text)
    assert writes() == before and enrolled() == {sec('CS101')}
    english = chat(client, 'Please cancel my initial registration for CS101, section A.').json()
    assert 'timetable was not changed' in english['message'] and not CJK.search(english['message'])
    chinese = chat(client, '幫我取消初選登記 CS101 A 班').json()
    assert chinese['message'].startswith('目前不是初選期間') and '正式課表沒有變更' in chinese['message']
    for message, prefix in (('Can I cancel my pending registration for CS101 A?', 'Initial registration is not open'),
                            ('我可以取消 CS101 A 班的初選登記嗎？', '目前不是初選期間')):
        response = chat(client, message, key=None)
        data = response.json()
        assert response.status_code == 200 and data['mode'] == 'student_query', data
        assert data['answer'].startswith(prefix) and data['registration']['phase'] == 'ADD_DROP', data
        assert data.get('action') is None
    assert writes() == before and enrolled() == {sec('CS101')}
    # Without "initial", a drop during add/drop is still a drop.
    assert chat(client, 'Please drop CS101, section A.').json()['action']['status'] == 'DROPPED'

    # During initial registration the same words register and cancel a pending registration.
    registered = chat(client, 'Please register me for CS101, section A in initial registration.', term=INITIAL).json()
    assert registered['action']['status'] == 'PENDING'
    cancelled = chat(client, 'Please cancel my registration for CS101, section A.', term=INITIAL).json()
    assert cancelled['action']['status'] == 'CANCELLED' and enrolled(INITIAL) == set()


def test_a_section_the_course_does_not_have_is_never_replaced_by_another(client):
    """Review: "CS201 section AB" added section A, the only section of CS201."""
    signin(client)
    before = writes()
    for label, message in (('AB', 'Please enroll me in CS201 section AB.'),
                           ('AB', 'Please add CS201 class AB.'), ('A-2', 'Please add CS201 section A-2.'),
                           ('A LAB', 'Please add CS201 section A Lab.'), ('A, LAB', 'Please add CS201 section A, Lab.'),
                           ('A OR B', 'Please add CS201 section A or B.'),
                           ('A-2', 'Please add CS201 section number: A-2.'),
                           ('A-2', 'Please add CS201 A-2.'), ('MORNING1', 'Please add CS201 section MORNING1.')):
        english = chat(client, message).json()
        assert english['mode'] == 'clarify' and english['answer'].startswith(f'I could not find section "{label}"'), english
        assert [choice['section_id'] for choice in english['choices']] == [sec('CS201')]
    for label, message in (('AB', '我要加選 CS201 AB 班'), ('AB', '幫我加選 CS201 班號 AB'),
                           ('A-2', '我要加選 CS201 班號 A-2'), ('A-2', '幫我加選 CS201 A-2 班'),
                           ('A LAB', '我要加選 CS201 班號 A Lab'), ('A LAB', '我要加選 CS201 A Lab 班')):
        chinese = chat(client, message).json()
        assert chinese['mode'] == 'clarify' and chinese['answer'].startswith(f'找不到你指定的班別「{label}」'), chinese
        assert [choice['section_id'] for choice in chinese['choices']] == [sec('CS201')]
    # A valid label that the course does not have, and two different sections in one request.
    for message in ('Please enroll me in CS101, section Z.', 'Please enroll me in CS101 section A, section B.',
                    'Can I take CS201 section AB?'):
        data = chat(client, message).json()
        assert data['mode'] == 'clarify' and len(data['choices']) >= 1, (message, data)
    assert writes() == before and enrolled() == set()
    # Choosing an offered section is explicit, so the same request then adds that section.
    prompt = 'Please enroll me in CS201 section AB.'
    listed = chat(client, prompt).json()
    chosen = chat(client, prompt, section_id=sec('CS201'), choice_key=listed['choice_key']).json()
    assert chosen['mode'] == 'add_course' and chosen['action']['section_id'] == sec('CS201')
    # A drop with a section the student does not have lists the student's own section of that course.
    drop = chat(client, '我要退選 CS201 B 班').json()
    assert drop['mode'] == 'clarify' and [choice['section_id'] for choice in drop['choices']] == [sec('CS201')]
    assert enrolled() == {sec('CS201')}


def test_students_can_use_full_section_labels_in_both_languages(client):
    signin(client)
    with SessionLocal.begin() as db:
        db.get(Section, sec('CS201')).section_no = 'A-2'
    for message, status in (('Please add CS201 section A-2.', 'ENROLLED'), ('我要退選 CS201 班號 A-2', 'DROPPED'),
                            ('我要加選 CS201 班號 A-2', 'ENROLLED'), ('Please drop CS201 section A-2.', 'DROPPED')):
        data = chat(client, message).json()
        assert data['action']['status'] == status and data['action']['section_no'] == 'A-2', data
    label = 'Morning-Lab-Group-12345678901234'
    assert len(label) == 32
    with SessionLocal.begin() as db:
        db.get(Section, sec('CS201')).section_no = label
    added = chat(client, f'Please add CS201 section {label}.').json()
    assert (added['action']['section_id'], added['action']['section_no']) == (sec('CS201'), label)
    assert chat(client, '我要加選 CS101A班').json()['action']['section_id'] == sec('CS101')


def test_multi_word_labels_and_real_course_codes_are_matched_to_the_catalog(client):
    signin(client)
    with SessionLocal.begin() as db:
        seed_section(db, 'main', 'CS201', 'A Lab', uid('teacher/lin'), 30, [(5, '10:30', '12:00', 'TEST')])
        seed_section(db, 'main', 'CS201', 'ALab', uid('teacher/lin'), 30, [(5, '10:30', '12:00', 'TEST')])
        db.add(Course(id=uid('course/CS101A'), code='CS101A', title='專題研究', department_id=uid('dep/CS')))
        db.flush()
        seed_section(db, 'main', 'CS101A', 'B', uid('teacher/lin'), 30, [(4, '13:00', '14:00', 'TEST')])
    for message, status in (('Please add CS201, section A Lab.', 'ENROLLED'), ('我要退選 CS201 A Lab 班', 'DROPPED'),
                            ('我要加選 CS201 班號 A Lab', 'ENROLLED'), ('Please drop CS201 A Lab.', 'DROPPED')):
        action = chat(client, message).json()['action']
        assert action['status'] == status and action['section_id'] == sec('CS201', 'A Lab')
    assert chat(client, 'Please add CS101A.').json()['action']['section_id'] == sec('CS101A', 'B')
    assert chat(client, '我要退選 CS101A班').json()['action']['section_id'] == sec('CS101A', 'B')


def test_polite_words_do_not_bypass_registration_conditions(client):
    signin(client)
    before = writes()
    for message in ('Please add CS101 section A if you can find it offered on Friday.',
                    'Please add CS101 section A if possible on Friday.', '如果 CS101 A 班是週五的話就幫我加選',
                    'Please add CS101 section A only on Friday.', '我要加選 CS101 A 班（限週五授課）',
                    'Please add CS101 section A on Friday.', '我要加選 CS101 A 班，若是週五授課',
                    'Please add CS101 A when seats become available.', '等有名額再幫我加選 CS101 A 班'):
        data = chat(client, message).json()
        assert data['mode'] == 'clarify' and data.get('choice_key') is None and data.get('action') is None, (message, data)
    assert writes() == before and enrolled() == set()
    added = chat(client, 'Please add CS101 section A if possible.').json()
    assert added['action']['status'] == 'ENROLLED' and enrolled() == {sec('CS101')}
    assert chat(client, 'If you could, please drop CS101 section A.').json()['action']['status'] == 'DROPPED'


def test_unresolved_section_and_daypart_requests_do_not_auto_enroll(client):
    signin(client)
    before = writes()
    for message, label in (('我要加選 CS201 甲班', '甲'), ('我要加選 CS201 實驗A班', '實驗A'),
                           ('Please add CS201 lab.', 'LAB')):
        data = chat(client, message).json()
        assert data['mode'] == 'clarify' and label in data['answer'], data
        assert [choice['section_id'] for choice in data['choices']] == [sec('CS201')]
    for message in ('我要加選下午的 CS201', 'Please add the evening CS201 class.',
                    'Please add CS201 section A in the evening.', 'Please add CS201 tomorrow.',
                    'Please add Data Structures after I check my other plans.', '確認課表後再幫我加選 CS201'):
        data = chat(client, message).json()
        assert data['mode'] == 'clarify' and not data.get('choice_key'), data
    assert writes() == before and enrolled() == set()


def test_literal_section_and_school_context_are_resolved_separately(client):
    signin(client)
    with SessionLocal.begin() as db:
        db.get(Section, sec('CS201')).section_no = 'Morning Lab'
    add = chat(client, 'Please add CS201 section Morning Lab, at NTUST.').json()
    assert add['action']['section_no'] == 'Morning Lab', add
    drop = chat(client, 'Please drop CS201 section Morning Lab for this term.').json()
    assert drop['action']['status'] == 'DROPPED', drop
    chinese = chat(client, '我要加選 CS201 班號 Morning Lab').json()
    assert chinese['action']['section_no'] == 'Morning Lab', chinese


def test_catalog_checks_full_course_mentions_even_if_model_only_returns_one(client, monkeypatch):
    signin(client)
    before = writes()

    async def first_course_only(message, language):
        hint = '資料結構' if language == 'zh' else 'Data Structures'
        return registration_agent.Intent(intent='add_course', course=hint, explicit_request=True), {'stub': True}

    monkeypatch.setattr(registration_agent, 'parse_intent', first_course_only)
    for message in ('Please add Data Structures and Database Design.',
                    'Please add Quantum Basket Weaving and Data Structures.',
                    'Please add Data Structures and Quantum Basket Weaving.',
                    'Please add Data Structures, section A, and Quantum Basket Weaving.',
                    'Please add Data Structures and Quantum.',
                    'Please add Quantum and Data Structures.',
                    '可以幫我把資料結構和資料庫設計都加進課表嗎？',
                    '請幫我加選資料結構和棋。'):
        data = chat(client, message).json()
        assert data['mode'] == 'clarify' and not data.get('choice_key'), data
    assert writes() == before and enrolled() == set()
    assert chat(client, 'Please add Data Structures, section A, and thank you.').json()['action']['course_code'] == 'CS201'


def test_model_cannot_invent_or_reverse_the_requested_operation(client, monkeypatch):
    signin(client)
    before = writes()
    monkeypatch.setattr(settings, 'chat_stub', False)
    monkeypatch.setattr(settings, 'llama_base_url', 'http://192.0.2.10:11434')

    async def wrong_direction(system, message, schema, *, purpose, **kwargs):
        return {'intent': 'drop_course' if purpose == 'chinese_intent' else 'add_course',
                'course': 'CS101', 'section': 'A', 'explicit_request': True}

    monkeypatch.setattr(llama, 'chat_json', wrong_direction)
    for message in ('Please drop CS101 A.', 'CS101 section A', '幫我把 CS101 A 班加進課表'):
        data = chat(client, message).json()
        assert data['mode'] == 'clarify' and data.get('action') is None and data.get('choice_key') is None, data
    assert writes() == before and enrolled() == set()


def test_confirmation_cannot_convert_an_initial_choice_to_add_or_drop(client, monkeypatch):
    signin(client)
    add_prompt = 'Please add CS101.'
    add_key = chat(client, add_prompt, term=INITIAL).json()['choice_key']
    assert chat(client, 'Please add CS201 section A.', term=INITIAL).json()['action']['status'] == 'PENDING'
    drop_prompt = '我要退選 CS201 Z 班'
    drop_choice = chat(client, drop_prompt, term=INITIAL).json()
    assert drop_choice['choice_action'] == 'cancel'

    monkeypatch.setattr(registration, 'now', lambda db: FIXED + timedelta(days=9))
    signin(client, 'admin')
    allocation = client.post(f'/api/v1/admin/terms/{INITIAL}/allocation')
    assert allocation.status_code == 200 and allocation.json()['accepted_count'] == 1, allocation.text
    signin(client)
    before = writes()
    for message, section_id, choice_key in ((add_prompt, sec('CS101', slug='initial'), add_key),
                                             (drop_prompt, sec('CS201', slug='initial'), drop_choice['choice_key'])):
        response = chat(client, message, term=INITIAL, section_id=section_id, choice_key=choice_key)
        assert response.status_code == 409 and response.json()['code'] == 'CHAT_CHOICE_INVALID', response.text
    assert writes() == before and enrolled(INITIAL) == {sec('CS201', slug='initial')}


def test_confirmation_is_bound_to_original_message_student_and_offered_section(client, monkeypatch):
    signin(client)
    prompt = 'Please add CS101.'
    offered = chat(client, prompt, key='offer').json()
    choice_key, section_id = offered['choice_key'], sec('CS101')
    assert chat(client, prompt, key='offer').json() == offered
    for message, chosen, proof in ((prompt, section_id, None), (prompt, sec('CS201'), choice_key),
                                   ('Please drop CS101.', section_id, choice_key)):
        rejected = chat(client, message, section_id=chosen, choice_key=proof)
        assert rejected.status_code == 409 and rejected.json()['code'] == 'CHAT_CHOICE_INVALID'
    signin(client, 'student02')
    assert chat(client, prompt, section_id=section_id, choice_key=choice_key).json()['code'] == 'CHAT_CHOICE_INVALID'
    signin(client)

    async def unexpected_model_call(*args, **kwargs):
        raise AssertionError('Choice confirmation must use the offered action')

    monkeypatch.setattr(registration_agent, 'parse_intent', unexpected_model_call)
    added = chat(client, prompt, section_id=section_id, choice_key=choice_key, key='confirmed').json()
    assert added['action']['status'] == 'ENROLLED' and added['action']['section_id'] == section_id
    assert chat(client, prompt, section_id=section_id, choice_key=choice_key, key='confirmed').json() == added
    assert chat(client, prompt, key='offer').json() == offered
    assert chat(client, prompt, section_id=section_id, choice_key=choice_key).json()['code'] == 'CHAT_CHOICE_INVALID'


def windows(plan):
    return [(item.weekday, f'{item.start_time:%H:%M}', f'{item.end_time:%H:%M}') for item in plan.available_times]


def test_trial_schedule_keeps_every_day_time_and_count_the_student_named():
    """Review: "two courses, Tuesday morning and Thursday afternoon" became three courses on Tuesday
    only in English, and Thursday morning in Chinese."""
    model = {'tool': 'recommend', 'topic': 'RF', 'track_code': 'rf_microwave', 'target_count': 3,
             'available_times': [{'weekday': 2, 'start_time': '08:00', 'end_time': '12:00'}]}
    wanted = [(2, '08:00', '12:00'), (4, '13:00', '18:00')]
    for message in ('Recommend two RF courses, Tuesday morning and Thursday afternoon.',
                    'Build a trial schedule of two RF courses on Tuesday morning and Thursday afternoon.',
                    '推薦兩門 RF 的課，週二上午與週四下午'):
        plan = chat_agent.ground_plan(model, message)
        assert (plan.target_count, windows(plan)) == (2, wanted), message
        local = chat_agent.local_roadmap_plan(message, 'rf_microwave')
        assert (local.target_count, windows(local)) == (2, wanted), message
    assert windows(chat_agent.ground_plan(model, '週二、週四上午，推薦兩門 RF')) == [(2, '08:00', '12:00'), (4, '08:00', '12:00')]
    assert windows(chat_agent.ground_plan(model, 'RF courses on Friday afternoon')) == [(5, '13:00', '18:00')]
    assert windows(chat_agent.ground_plan(model, '週二 09:00-12:00、週四 13:00-17:00 的 RF 課')) == [
        (2, '09:00', '12:00'), (4, '13:00', '17:00')]
    assert windows(chat_agent.ground_plan(model, 'RF 的課，週二上午，週五沒空')) == [(2, '08:00', '12:00')]
    # The model's count is kept when the student wrote it; a count outside 1-5 is asked again.
    assert chat_agent.ground_plan({**model, 'target_count': 4}, 'Recommend 4 RF courses').target_count == 4
    assert chat_agent.ground_plan(model, '推薦 8 門 RF 的課').tool == 'clarify'
    assert chat_agent.ground_plan(model, '我有一個問題：RF 要修什麼').target_count == 3


def test_trial_schedule_applies_exclusions_and_asks_about_invalid_times():
    model = {'tool': 'recommend', 'topic': 'RF', 'available_times': [
        {'weekday': 2, 'start_time': '00:00', 'end_time': '23:59'}]}
    cases = (
        ('I am available weekdays except Tuesday morning and all day Thursday.',
         [(1, '00:00', '23:59'), (2, '00:00', '08:00'), (2, '12:00', '23:59'),
          (3, '00:00', '23:59'), (5, '00:00', '23:59')]),
        ('平日都可以，除了週二上午和週四整天。',
         [(1, '00:00', '23:59'), (2, '00:00', '08:00'), (2, '12:00', '23:59'),
          (3, '00:00', '23:59'), (5, '00:00', '23:59')]),
        ('推薦 RF 的課，週二和週四下午，週二沒空', [(4, '13:00', '18:00')]),
        ('只試排週二和週四的 RF 課，週二沒空', [(4, '00:00', '23:59')]),
        ('Recommend RF courses, Tuesdays and Thursdays only.', [(2, '00:00', '23:59'), (4, '00:00', '23:59')]),
        ('RF courses. I cannot attend Tuesdays or Thursdays.', [(d, '00:00', '23:59') for d in (1, 3, 5, 6, 7)]),
        ('RF courses. I am unavailable Monday through Friday.', [(6, '00:00', '23:59'), (7, '00:00', '23:59')]),
        ('請試排 RF 的課，週一到週五都沒空', [(6, '00:00', '23:59'), (7, '00:00', '23:59')]),
        ('RF courses on weekdays only.', [(d, '00:00', '23:59') for d in range(1, 6)]),
        ('RF courses on weekdays except Friday.', [(d, '00:00', '23:59') for d in range(1, 5)]),
        ('平日除了週五，幫我試排 RF', [(d, '00:00', '23:59') for d in range(1, 5)]),
        ('RF courses on Tuesday and Thursday afternoons, but I am unavailable Tuesday and Thursday 14:00 to 16:00.',
         [(2, '13:00', '14:00'), (2, '16:00', '18:00'), (4, '13:00', '14:00'), (4, '16:00', '18:00')]),
        ('試排 RF，週二至四下午', [(d, '13:00', '18:00') for d in (2, 3, 4)]),
        ('RF courses. Tuesdays 9 a.m. to 2 p.m., except Tuesdays 10:00 to 11:00.',
         [(2, '09:00', '10:00'), (2, '11:00', '14:00')]),
        ('我要找 RF 的課，週四下午2點到4點', [(4, '14:00', '16:00')]),
        ('Recommend RF courses, Tuesday 16:00 to 10:00.', None),
        ('Recommend RF courses, weekdays 9–11.', None),
        ('推薦 RF 的課，週二下午，但是週二沒空', None),
    )
    for message, expected in cases:
        for plan in (chat_agent.ground_plan(model, message), chat_agent.local_roadmap_plan(message, 'rf_microwave')):
            if expected is None:
                assert plan.tool == 'clarify' and plan.availability_unclear, message
            else:
                assert plan.tool == 'recommend' and windows(plan) == expected, message


def test_registration_requests_are_masked_before_the_model_like_queries(client, monkeypatch):
    """Review: the registration agent sent the raw sentence to the model; the query path masked it."""
    signin(client)
    monkeypatch.setattr(settings, 'chat_stub', False)
    monkeypatch.setattr(settings, 'llama_base_url', 'http://192.0.2.10:11434')
    seen = []

    async def model(system, message, schema, *, purpose, **_kwargs):
        seen.append((purpose, message))
        if purpose == 'course_plan':
            return {'tool': 'courses', 'keyword': 'CS201'}
        return registration_agent.stub_intent(message, 'zh' if purpose == 'chinese_intent' else 'en')

    monkeypatch.setattr(llama, 'chat_json', model)
    # The student's own name, e-mail addresses, a phone number and a password. (A login or student
    # number such as student01 is answered by the privacy guard before any model call.)
    secrets = ('示範同學 01', 'me＠mail．example．com', 'me@mail.example.com', '0912-345-678',
               '０９１２－３４５－６７８', 'demo-secret', '+886-912-345-678', 'fixtureSecret97!',
               'three secret words', '0912‑345‑678')
    english = chat(client, 'Please enroll me in CS101, section A. I am 示範同學 01, call 0912-345-678, '
                           'my password is demo-secret').json()
    chinese = chat(client, '信箱me＠mail．example．com，電話０９１２－３４５－６７８，幫我把 CS201 A 班加進課表').json()
    for message, marker in (('Show courses for CS201. Call +886-912-345-678. My password is fixtureSecret97!', '[redacted]'),
                            ('查詢 CS201，電話0912‑345‑678。我的密碼是「three secret words」。', '[個資]')):
        query = chat(client, message).json()
        assert query['mode'] == 'sql_query' and query['agent']['graph'] == 'course_assistant', query
        assert seen[-1][0] == 'course_plan' and marker in seen[-1][1], seen
    assert [purpose for purpose, _ in seen] == ['english_intent', 'chinese_intent', 'course_plan', 'course_plan']
    assert all(code in text for code, (_, text) in zip(('CS101', 'CS201', 'CS201', 'CS201'), seen))
    assert not any(secret in text for secret in secrets for _, text in seen), seen
    assert '[redacted]' in seen[0][1] and '[個資]' in seen[1][1]
    assert seen[1][1].count('，') == 2
    # The guards and the course match still read the original sentence.
    assert english['mode'] == 'add_course' and chinese['mode'] == 'add_course'


def test_unclear_english_recording_is_explained_in_english():
    english = voice.unclear('Please enroll me in', 'UNCLEAR')
    assert english.message.startswith('I could not hear that clearly') and english.details['language'] == 'en'
    chinese = voice.unclear('我要加選臺科大', 'UNCLEAR')
    assert chinese.message.startswith('沒有聽清楚') and chinese.details['language'] == 'zh'
    assert 'language' not in voice.unclear(status='SILENT').details


def test_timetable_eligibility_and_all_course_requests_match_in_both_languages(client):
    """Review (v3.5.2): the assistant timetable named no section, 「我可以修…嗎」 was answered with a
    catalog list instead of an eligibility check, "my classes" listed the catalog, and "drop all my
    courses" was read as a course name."""
    signin(client)
    assert chat(client, 'Please enroll me in CS101, section A.').json()['mode'] == 'add_course'
    english = chat(client, 'What is my timetable?').json()
    assert 'Your enrolled courses:\n• CS101 Programming, section A: Mon 09:00-10:30' in english['answer']
    chinese = chat(client, '我的課表').json()
    assert '正式課表：\n• CS101 程式設計 A 班 星期一 09:00-10:30' in chinese['answer']
    monday = chat(client, 'Show my classes on Monday').json()
    assert monday['mode'] == 'student_query' and 'get_my_timetable' in monday['agent']['tools']
    assert 'CS101 Programming, section A' in monday['answer'] and 'CS201' not in monday['answer']

    before = writes()
    # 「我可以修…嗎」 and 「我可以加選…嗎」 use the same eligibility tool, like "Can I take …?".
    for message in ('我可以修 CS201 嗎？', 'CS201 可以修嗎？', '我能修資料結構嗎'):
        answer = chat(client, message).json()
        assert answer['agent']['graph'] == 'registration_agent' and 'check_eligibility' in answer['agent']['tools'], message
        assert answer['answer'].startswith('可以。CS201 資料結構 A 班：目前符合加選條件'), message
    unknown = chat(client, '我可以修 CS101 Z 班嗎').json()
    assert unknown['answer'].startswith('找不到你指定的班別「Z」') and len(unknown['choices']) == 2
    assert chat(client, '我修過 CS101 嗎').json()['agent']['graph'] == 'course_assistant'
    for message in ('drop all my courses', 'Please drop all of my classes.', 'Drop everything',
                    '幫我退選所有課', '我要把課全部退掉'):
        answer = chat(client, message).json()
        assert answer['mode'] == 'clarify' and answer['answer'].startswith(
            ('I can add or drop one course', '我一次只能')), message
    assert writes() == before
