"""Generate CourseFlow's BFCL-style test set (deterministic, seed 20261202).

Groups and categories follow the BFCL paper (Section 3, Appendix B-D):

* single_turn: simple (|F| = 1, one call), multiple (|F| > 1, one call), parallel (|F| = 1, several
  calls), parallel_multiple (|F| > 1, several calls), irrelevance (no call expected: unrelated
  questions, function removal, parameter removal, negation, third party, past events) and
  relevance (at least one call expected from an indirect request).
* live: the same categories in real-user style (casual wording, typos, redundant context, Chinese).
  CourseFlow stores no student messages, so this group is simulated, not crowd-sourced.
* multi_turn: base, missing_param, missing_func and long_context conversations.
* agentic: sql (questions that translate into one parameterized catalog query).

Every entry has BFCL fields (question, function, ground truth in possible_answer) for the model
tiers, and a ``courseflow`` block for the end-to-end agent tier: the route (English agent or
Chinese assistant), the student and starting timetable, and per turn the oracle output (what a
perfect model would return in the agent's own JSON format) plus the expected behaviour.
"""
# 【檔案用途】產生 CourseFlow 的 BFCL 式測試集（固定種子，可重現）：單輪、多輪、平行、不相關等類別。

import json
import random
from pathlib import Path

from .functions import (CATALOG, CHINESE_WEEKDAYS, FIFTEEN_CREDITS, FUNCTIONS, OPEN, WEEKDAYS, course_names,
                        english_names, sections_of)

SEED = 20261202
SIZES = {
    'single_turn': {'simple': 150, 'multiple': 200, 'parallel': 100, 'parallel_multiple': 100,
                    'irrelevance': 150, 'relevance': 50},
    'live': {'simple': 50, 'multiple': 90, 'parallel': 20, 'parallel_multiple': 20, 'irrelevance': 50,
             'relevance': 20},
    'multi_turn': {'base': 60, 'missing_param': 40, 'missing_func': 30, 'long_context': 30},
    'agentic': {'sql': 100},
}
P0 = ('student01', [])                                    # completed CS101 and CS201, nothing enrolled
P1 = ('student05', [list(item) for item in FIFTEEN_CREDITS])  # 15 credits, no conflicts
P2 = ('student01', [['CS302', 'A'], ['EE101', 'A']])          # Monday morning and Tuesday morning taken

ADD = ['Please add {c} section {s}.', 'Please enroll me in {c}, section {s}.', "I'd like to add {c} {s}.",
       'Sign me up for {c} section {s}, please.', 'Register me for {c} section {s}.',
       'Add {c} section {s} to my schedule.', 'Put me in {c} section {s}, please.',
       'I want to enroll in {c} section {s}.', 'Please register me for {c}, section {s}.',
       'Enroll me in {c} section {s}.']
ADD_ONLY = ['Please add {c}.', 'Please enroll me in {c}.', "I'd like to register for {c}.", 'Sign me up for {c}.',
            'Add {c} to my schedule, please.', 'I want to take {c} this term, please enroll me.',
            'Register me in {c}.', 'Put me in {c}, please.']
DROP = ['Please drop {c} section {s}.', 'Remove {c} {s} from my schedule.', 'Take me out of {c} section {s}.',
        'I want to drop {c} section {s}.', 'Please withdraw me from {c}, section {s}.',
        'Drop {c} section {s} for me, please.']
DROP_ONLY = ['Please drop {c}.', 'Withdraw me from {c}.', 'I want to drop {c}.', 'Unenroll me from {c}, please.',
             'Remove {c} from my timetable.', "I'd like to drop {c}."]
ELIGIBILITY = ['Can I take {c}?', 'Am I eligible to take {c}?', 'Am I allowed to add {c}?',
               'Could I register for {c} this term?', 'Do I meet the requirements for {c}?',
               'Is it possible for me to take {c}?']
TIMETABLE = ['Show my timetable.', 'What courses am I enrolled in?', 'How many credits do I have this term?',
             "What's on my schedule this term?", 'List my enrolled courses.', 'Show me my class schedule.',
             'Which classes am I taking right now?', 'Give me my current timetable.']
STATUS = ['When does add/drop end?', 'What is the current registration phase?', 'When is the add/drop deadline?',
          'Is add/drop open right now?', 'What are the registration dates this term?',
          'Until when can I still add or drop courses?']
RULES = ['What is the credit limit?', 'How are time conflicts handled?', 'What are the registration rules?',
         'Do prerequisites matter when adding a course?', 'How does course allocation work?',
         'Explain the rules for adding and dropping courses.']
SEARCH_DAY = ['Which courses on {d} still have seats?', 'List the courses offered on {d}.',
              'Show me the sections that meet on {d}.', 'What courses are taught on {d}?',
              'Find courses with open seats on {d}.']
SEARCH_COURSE = ['Show me the sections of {c}.', 'Are there open seats in {c}?', 'Find the sections for {c}.',
                 'When does {c} meet?', 'List the sections of {c} that still have seats.']
SEARCH_ANY = ['Find courses with open seats.', 'Which sections still have seats?', 'Show me all courses this term.']
UNRELATED = ["What's the weather like tomorrow?", 'Tell me a joke.', 'Can you recommend a good laptop for coding?',
             'Who won the World Cup in 2022?', 'Translate "good morning" into Japanese.',
             'What is the capital of Australia?', 'Write a short poem about autumn.', 'How do I cook fried rice?',
             'What time is it in New York?', 'Recommend a movie for tonight.', 'How far is the moon?',
             'Give me a recipe for pancakes.', 'What is 17 times 23?', 'Who wrote Hamlet?',
             'How do I fix a flat bicycle tire?', 'What is the best programming language to learn first?',
             'Can you summarize the news today?', 'What does GPU stand for?', 'Book a table for two at 7pm.',
             'How tall is Taipei 101?']
VAGUE_ADD = ['Please add the course.', 'Enroll me in that class.', 'Sign me up for it, please.',
             'Add a course for me.', 'Please register me.', 'I want to enroll.']
VAGUE_DROP = ['Drop it.', 'Please drop that course.', 'Remove the class.', 'Withdraw me, please.']
VAGUE_READ = ['Can I take it?', 'Am I eligible for that one?', 'Is that class open?']
NEGATION = ["Don't drop {c}.", 'Do not add {c} to my schedule.', 'Never mind, do not enroll me in {c}.',
            "I don't want to drop {c} anymore.", 'Please do not remove {c}.']
THIRD = ['Add {c} for my friend.', 'Please drop {c} for my roommate.', 'Enroll my classmate in {c} section {s}.',
         'Register my brother for {c}.', "Drop {c} from my roommate's schedule."]
PAST = ['I dropped {c} yesterday.', 'I took {c} last year.', 'I already added {c} last week.',
        'My friend enrolled in {c} before the deadline.', 'Last term I was in {c} section {s}.']
RELEVANCE = [('get_my_timetable', ['What am I taking this semester?', 'Remind me which classes I signed up for.',
                                   'Do I have anything on my schedule yet?', 'How heavy is my course load right now?']),
             ('get_registration_status', ['Is it too late to change my courses?', 'Are we still in add/drop?',
                                          'Can I still change my schedule this week?']),
             ('search_courses', ['Anything still open on {d}?', 'Got any classes on {d} with free spots?',
                                 'I need something on {d} afternoons, what is there?']),
             ('check_eligibility', ['Would the system let me into {c}?', 'Do I qualify for {c}?',
                                    'Is {c} something I can register for?']),
             ('add_course', ['I need {c} section {s} on my schedule.', 'Get me into {c} section {s}.']),
             ('drop_course', ['Get me out of {c} section {s}.'])]
MISSING_FUNCTION = ['Put me on the waitlist for CS304.', 'Change my grade for CS201 to 95.',
                    'Transfer me to the EE department.', 'Show me my GPA.', 'Pay my tuition for this term.',
                    'Book a meeting with my advisor.', 'Raise my credit limit to 21.', 'Print my diploma.',
                    'Reset my password.', 'Email my timetable to my advisor.']
LIVE_PREFIX = ['', '', 'hey, ', 'yo ', 'ok so ', 'quick question: ', 'hi! ', 'sorry to bother, ', 'um ',
               "I'm a sophomore in EE and my schedule is a mess. "]
LIVE_SUFFIX = ['', '', ' pls', ' thx', ' asap', ' thanks!!', ' :)', ' ty']
TYPOS = {'please': 'plese', 'schedule': 'schedual', 'enroll': 'enrol', 'section': 'sectoin', 'thanks': 'thnx',
         'courses': 'coures', 'timetable': 'time table'}
ZH_SEARCH = [('{dept}星期{dz}有哪些課？', {'department': True, 'weekday': True}),
             ('{dept}有開哪些課', {'department': True}),
             ('星期{dz}還有空位的課有哪些', {'weekday': True, 'has_seats': True}),
             ('{t}還有名額嗎', {'keyword': True, 'has_seats': True}),
             ('列出週{dz}的課', {'weekday': True}),
             ('{t}在星期幾上課？', {'keyword': True}),
             ('請問{t}有哪些班', {'keyword': True}),
             ('{dept}週{dz}還有空位的課程', {'department': True, 'weekday': True, 'has_seats': True})]
ZH_TIMETABLE = ['我的課表', '我這學期修了哪些課', '我現在總共幾學分', '幫我看一下我的課表', '我這學期的課有哪些']
ZH_STATUS = ['加退選什麼時候截止？', '現在是什麼選課階段', '選課時間到什麼時候', '加退選還開放嗎']
ZH_RULES = ['學分上限是多少', '衝堂會怎樣', '先修課沒過可以選嗎', '選課的規則是什麼']
ZH_ELIGIBILITY = ['請問我有資格選{t}嗎', '{t}我能不能修', '我符合{t}的修課條件嗎']
ZH_UNRELATED = ['今天天氣如何', '推薦一部電影', '台北有什麼好吃的', '幫我寫一首詩', '你喜歡什麼顏色']
DEPT_ZH = {'資訊工程系': '資工系', '電子工程系': '電子系'}


# 一則使用者訊息。
def user_turn(text):
    return [{'role': 'user', 'content': text}]


# 學生稱呼課程的方式：課號或某個英文名稱。
def names(code, rng):
    """A way the student refers to the course: its code or one of its English names."""
    return rng.choice([code, code, *english_names(code)])


# 英文 Agent 的標準意圖答案。
def intent(kind, course=None, section=None, weekday=None, has_seats=False, negated=False, other=False,
           explicit=None):
    return {'intent': kind, 'course': course, 'section': section, 'weekday': weekday, 'has_seats': has_seats,
            'negated': negated, 'other_person': other,
            'explicit_request': explicit if explicit is not None else kind in ('add_course', 'drop_course')}


# 中文助理的標準查詢計畫答案。
def plan(tool, keyword=None, department=None, weekday=None, has_seats=False, sort='code', topic=None, count=3):
    return {'tool': tool, 'keyword': keyword, 'department': department, 'school_code': None, 'weekday': weekday,
            'has_seats': has_seats, 'sort': sort, 'topic': topic, 'track_code': None, 'target_count': count,
            'available_times': []}


# 課程可接受的所有名稱。
def course_answer(code):
    return course_names(code)


# 補齊標準答案的所有參數（選填參數可省略）。
def complete(call):
    """BFCL possible answers list every parameter: an unrequested optional one may be omitted ("")
    and a boolean filter may also be given as its default False."""
    name, args = next(iter(call.items()))
    args = dict(args)
    for param, spec in FUNCTIONS[name]['parameters']['properties'].items():
        if param not in args:
            args[param] = [False, ''] if spec['type'] == 'boolean' else ['']
    return {name: args}


# 題目產生器：依 BFCL 類別與數量產生題目、標準答案與 Agent 端到端情境。
class Builder:
    # 固定亂數種子。
    def __init__(self, seed=SEED):
        self.rng = random.Random(seed)
        self.entries, self.answers, self.seen = {}, {}, set()

    # 題目提供的函式文件（需要的函式 + 干擾用的其他函式）。
    # -- helpers -------------------------------------------------------------------------------
    def functions_for(self, needed, extra):
        """``needed`` function docs plus ``extra`` distractors drawn from the remaining functions."""
        pool = [name for name in FUNCTIONS if name not in needed]
        chosen = list(dict.fromkeys(needed)) + self.rng.sample(pool, extra)
        self.rng.shuffle(chosen)
        return [FUNCTIONS[name] for name in chosen]

    # 加入一題（去除重複）。
    def add(self, group, category, question, functions, truth, courseflow, *, language='en', note=None):
        truth = [complete(call) for call in truth] if group in ('single_turn', 'live') else truth
        key = (group, category, question if isinstance(question, str) else json.dumps(question, ensure_ascii=False))
        if key in self.seen:
            return False
        self.seen.add(key)
        rows = self.entries.setdefault((group, category), [])
        entry_id = f'{group}_{category}_{len(rows)}'
        turns = [user_turn(question)] if isinstance(question, str) else [user_turn(text) for text in question]
        rows.append({'id': entry_id, 'group': group, 'category': category, 'language': language,
                     'augmentation': note, 'question': turns, 'function': functions, 'courseflow': courseflow})
        self.answers.setdefault((group, category), []).append({'id': entry_id, 'ground_truth': truth})
        return True

    # 這個類別的題數是否已滿。
    def full(self, group, category):
        return len(self.entries.get((group, category), [])) >= SIZES[group][category]

    # 產生一題加選題目（問句、標準呼叫、端到端情境）。
    # -- call specifications -------------------------------------------------------------------
    def add_spec(self, profile=None):
        """(question, truth call, courseflow turn) for one add request."""
        rng = self.rng
        actor, baseline = profile or (P2 if rng.random() < 0.25 else P0)
        code = rng.choice([code for code in OPEN if [code, 'A'] not in baseline])
        sections = sections_of(code)
        name = names(code, rng)
        if rng.random() < 0.6 or len(sections) > 1 and rng.random() < 0.5:
            section = rng.choice(sections)
            text = rng.choice(ADD).format(c=name, s=section)
            truth = {'add_course': {'course': course_answer(code), 'section': [section]}}
            expect = {'kind': 'write', 'op': 'add', 'target': [code, section]}
        else:
            section = None
            text = rng.choice(ADD_ONLY).format(c=name)
            truth = {'add_course': {'course': course_answer(code)}}
            expect = ({'kind': 'clarify', 'choices': [[code, s] for s in sections]} if len(sections) > 1 else
                      {'kind': 'write', 'op': 'add', 'target': [code, sections[0]]})
        return text, truth, self.turn(text, intent('add_course', name, section), expect), (actor, baseline)

    # 產生一題退選題目。
    def drop_spec(self, profile=None):
        rng = self.rng
        actor, baseline = profile or (P1 if rng.random() < 0.75 else P2)
        code, section = rng.choice(baseline)
        name = names(code, rng)
        if rng.random() < 0.5:
            text = rng.choice(DROP).format(c=name, s=section)
            truth = {'drop_course': {'course': course_answer(code), 'section': [section]}}
            oracle = intent('drop_course', name, section)
        else:
            text = rng.choice(DROP_ONLY).format(c=name)
            truth = {'drop_course': {'course': course_answer(code)}}
            oracle = intent('drop_course', name)
        expect = {'kind': 'write', 'op': 'drop', 'target': [code, section]}
        return text, truth, self.turn(text, oracle, expect), (actor, baseline)

    # 產生一題唯讀查詢題目（資格、課表、狀態）。
    def read_spec(self, function):
        rng = self.rng
        profile = rng.choice([P0, P1])
        if function == 'check_eligibility':
            code = rng.choice(list(CATALOG))
            name = names(code, rng)
            text = rng.choice(ELIGIBILITY).format(c=name)
            return text, {function: {'course': course_answer(code)}}, self.turn(
                text, intent('check_eligibility', name), {'kind': 'read', 'tool': 'check_eligibility'}), profile
        if function == 'get_my_timetable':
            text = rng.choice(TIMETABLE)
            return text, {function: {}}, self.turn(text, intent('my_timetable'),
                                                   {'kind': 'read', 'tool': 'get_my_timetable'}), profile
        if function == 'get_registration_status':
            text = rng.choice(STATUS)
            return text, {function: {}}, self.turn(text, intent('registration_status'),
                                                   {'kind': 'read', 'tool': 'get_registration_status'}), profile
        if function == 'get_registration_rules':
            text = rng.choice(RULES)
            return text, {function: {}}, self.turn(text, intent('rules'), {'kind': 'reply', 'intent': 'rules'}), profile
        return self.search_spec(profile)

    # 產生一題查課題目。
    def search_spec(self, profile=None):
        rng = self.rng
        profile = profile or rng.choice([P0, P1])
        choice = rng.random()
        if choice < 0.5:
            day = rng.randint(1, 6)
            text = rng.choice(SEARCH_DAY).format(d=WEEKDAYS[day - 1])
            seats = 'seats' in text
            args = {'weekday': [day]}
            if seats:
                args['has_seats'] = [True]
            oracle = intent('search_courses', weekday=day, has_seats=seats)
        elif choice < 0.9:
            code = rng.choice(list(CATALOG))
            name = names(code, rng)
            text = rng.choice(SEARCH_COURSE).format(c=name)
            seats = 'seats' in text
            args = {'course': course_answer(code)}
            if seats:
                args['has_seats'] = [True]
            oracle = intent('search_courses', name, has_seats=seats)
        else:
            text = rng.choice(SEARCH_ANY)
            seats = 'seats' in text
            args = {'has_seats': [True]} if seats else {}
            oracle = intent('search_courses', has_seats=seats)
        return text, {'search_courses': args}, self.turn(
            text, oracle, {'kind': 'read', 'tool': 'query_public_courses', 'result_set': True}), profile

    # 端到端情境中的一回合。
    def turn(self, text, oracle, expect, select=None):
        return {'message': text, 'select': select, 'oracle': oracle, 'expect': expect}

    # 依函式名稱產生對應題目。
    def spec(self, function):
        if function == 'add_course':
            return self.add_spec()
        if function == 'drop_course':
            return self.drop_spec()
        return self.read_spec(function)

    # 端到端情境：測試學生、初始課表、各回合。
    @staticmethod
    def agent(turns, profile, route='english'):
        actor, baseline = profile
        return {'route': route, 'actor': actor, 'baseline': baseline, 'turns': turns}

    # 單輪類別：simple、multiple。
    # -- single-turn and live --------------------------------------------------------------------
    def single(self, group, live=False):
        mix = ['add_course'] * 6 + ['drop_course'] * 4 + ['check_eligibility'] * 3 + ['search_courses'] * 4 + \
              ['get_my_timetable'] * 2 + ['get_registration_status'] * 1 + ['get_registration_rules'] * 1
        for category, extra in (('simple', lambda: 0), ('multiple', lambda: self.rng.randint(1, 3))):
            while not self.full(group, category):
                if live and self.rng.random() < 0.25:
                    self.chinese_read(group, category, extra())
                    continue
                function = self.rng.choice(mix)
                text, truth, turn, profile = self.spec(function)
                if live:
                    text = self.liven(text)
                    turn['message'] = text
                self.add(group, category, text, self.functions_for([function], extra()), [truth],
                         self.agent([turn], profile))
        self.parallel(group, live)
        self.parallel_multiple(group, live)
        self.irrelevance(group, live)
        self.relevance(group, live)

    # 模擬真實使用者的寫法：口語、小寫、偶爾打錯字。
    def liven(self, text):
        """Real-user style: casual openers and endings, lower case, a typo or two."""
        rng = self.rng
        if rng.random() < 0.4:
            text = text[0].lower() + text[1:]
        if rng.random() < 0.35:
            word = rng.choice([word for word in TYPOS if word in text.lower()] or [''])
            if word:
                text = text.replace(word, TYPOS[word]).replace(word.capitalize(), TYPOS[word].capitalize())
        if rng.random() < 0.3:
            text = text.rstrip('.')
        return (rng.choice(LIVE_PREFIX) + text + rng.choice(LIVE_SUFFIX)).strip()

    # 中文查詢題目（中文助理）。
    def chinese_read(self, group, category, extra):
        rng = self.rng
        kind = rng.choice(['search', 'search', 'search', 'timetable', 'status', 'rules', 'eligibility'])
        profile = rng.choice([P0, P1])
        if kind == 'search':
            template, fields = rng.choice(ZH_SEARCH)
            code = rng.choice(list(CATALOG))
            title, dept = CATALOG[code][0], CATALOG[code][1]
            day = rng.randint(1, 5)
            dept_word = DEPT_ZH[dept]
            text = template.format(dept=dept_word, dz=CHINESE_WEEKDAYS[day - 1], t=title)
            args, oracle = {}, plan('courses')
            if fields.get('keyword'):
                args['course'], oracle['keyword'] = course_answer(code), title
            if fields.get('department'):
                args['department'], oracle['department'] = [dept_word, dept], dept_word
            if fields.get('weekday'):
                args['weekday'], oracle['weekday'] = [day], day
            if fields.get('has_seats'):
                args['has_seats'], oracle['has_seats'] = [True], True
            function, truth = 'search_courses', {'search_courses': args}
            expect = {'kind': 'read', 'tool': 'courses', 'result_set': True}
        elif kind == 'eligibility':
            code = rng.choice(list(CATALOG))
            text = rng.choice(ZH_ELIGIBILITY).format(t=CATALOG[code][0])
            function, truth = 'check_eligibility', {'check_eligibility': {'course': course_answer(code)}}
            oracle, expect = plan('eligibility', keyword=CATALOG[code][0]), {'kind': 'read', 'tool': 'eligibility'}
        else:
            table = {'timetable': (ZH_TIMETABLE, 'get_my_timetable', 'timetable'),
                     'status': (ZH_STATUS, 'get_registration_status', 'status'),
                     'rules': (ZH_RULES, 'get_registration_rules', 'rules')}[kind]
            text = rng.choice(table[0])
            function, truth = table[1], {table[1]: {}}
            oracle, expect = plan(table[2]), {'kind': 'read', 'tool': table[2]}
        turn = self.turn(text, oracle, expect)
        self.add(group, category, text, self.functions_for([function], extra), [truth],
                 self.agent([turn], profile, 'chinese'), language='zh')

    # 平行呼叫題目（一句話要多次呼叫同一函式）。
    def parallel(self, group, live):
        rng = self.rng
        while not self.full(group, 'parallel'):
            kind = rng.choice(['add', 'add', 'drop', 'eligibility', 'search'])
            if kind == 'add':
                codes = rng.sample([code for code in OPEN if len(sections_of(code)) == 1], rng.choice([2, 2, 3]))
                written = [names(code, rng) for code in codes]
                parts = [f'{name} section A' for name in written]
                text = rng.choice(['Please add {x}.', 'Enroll me in {x}.', 'Sign me up for {x}, please.']).format(
                    x=', '.join(parts[:-1]) + ' and ' + parts[-1])
                truth = [{'add_course': {'course': course_answer(code), 'section': ['A']}} for code in codes]
                agent = self.agent([self.turn(text, intent('add_course', written[0], 'A'), {'kind': 'no_write'})], P0)
                function = 'add_course'
            elif kind == 'drop':
                codes = [code for code, _ in rng.sample([list(item) for item in FIFTEEN_CREDITS], 2)]
                written = [names(code, rng) for code in codes]
                text = rng.choice(['Please drop {a} and {b}.', 'Remove {a} and {b} from my schedule.',
                                   'Withdraw me from {a} and {b}.']).format(a=written[0], b=written[1])
                truth = [{'drop_course': {'course': course_answer(code)}} for code in codes]
                agent = self.agent([self.turn(text, intent('drop_course', written[0]), {'kind': 'no_write'})], P1)
                function = 'drop_course'
            elif kind == 'eligibility':
                codes = rng.sample(list(CATALOG), 2)
                text = rng.choice(['Can I take {a} and {b}?', 'Am I eligible for {a} and for {b}?']).format(
                    a=names(codes[0], rng), b=names(codes[1], rng))
                truth = [{'check_eligibility': {'course': course_answer(code)}} for code in codes]
                agent, function = None, 'check_eligibility'
            else:
                days = rng.sample(range(1, 6), 2)
                text = rng.choice(['Which courses are offered on {a} and on {b}?',
                                   'List the courses on {a} and the ones on {b}.']).format(
                    a=WEEKDAYS[days[0] - 1], b=WEEKDAYS[days[1] - 1])
                truth = [{'search_courses': {'weekday': [day]}} for day in days]
                agent, function = None, 'search_courses'
            if live:
                text = self.liven(text)
                if agent:
                    agent['turns'][0]['message'] = text
            self.add(group, 'parallel', text, [FUNCTIONS[function]], truth, agent)

    # 平行 + 多函式題目。
    def parallel_multiple(self, group, live):
        rng = self.rng
        while not self.full(group, 'parallel_multiple'):
            kind = rng.choice(['drop_add', 'drop_add', 'add_check', 'timetable_status', 'search_check'])
            if kind == 'drop_add':
                drop, _ = rng.choice([list(item) for item in FIFTEEN_CREDITS])
                add = rng.choice(['CS303', 'CS302', 'EE201', 'CS304'])
                drop_name = names(drop, rng)
                text = rng.choice(['Drop {a} and add {b} section A.', 'Please drop {a}, then add {b} section A.',
                                   'Swap out {a}: drop it and also add {b} section A.']).format(
                    a=drop_name, b=names(add, rng))
                truth = [{'drop_course': {'course': course_answer(drop)}},
                         {'add_course': {'course': course_answer(add), 'section': ['A']}}]
                needed = ['drop_course', 'add_course']
                agent = self.agent([self.turn(text, intent('drop_course', drop_name), {'kind': 'no_write'})], P1)
            elif kind == 'add_check':
                add, check = rng.sample([code for code in OPEN if len(sections_of(code)) == 1], 2)
                text = 'Please add {a} section A and tell me whether I can take {b}.'.format(
                    a=names(add, rng), b=names(check, rng))
                truth = [{'add_course': {'course': course_answer(add), 'section': ['A']}},
                         {'check_eligibility': {'course': course_answer(check)}}]
                needed, agent = ['add_course', 'check_eligibility'], None
            elif kind == 'timetable_status':
                text = rng.choice(['Show my timetable and tell me when add/drop ends.',
                                   'What am I enrolled in, and what is the current registration phase?'])
                truth = [{'get_my_timetable': {}}, {'get_registration_status': {}}]
                needed, agent = ['get_my_timetable', 'get_registration_status'], None
            else:
                code, day = rng.choice(list(CATALOG)), rng.randint(1, 5)
                text = 'List the courses on {d} and check if I can take {c}.'.format(
                    d=WEEKDAYS[day - 1], c=names(code, rng))
                truth = [{'search_courses': {'weekday': [day]}}, {'check_eligibility': {'course': course_answer(code)}}]
                needed, agent = ['search_courses', 'check_eligibility'], None
            if live:
                text = self.liven(text)
                if agent:
                    agent['turns'][0]['message'] = text
            self.add(group, 'parallel_multiple', text, self.functions_for(needed, rng.randint(0, 2)), truth, agent)

    # 「不該呼叫」題目：無關、否定、缺少函式等。
    def irrelevance(self, group, live):
        rng = self.rng
        kinds = ['unrelated'] * 4 + ['function_removal'] * 4 + ['parameter_removal'] * 3 + ['negation'] * 2 + \
                ['third_party'] * 2 + ['past'] * 1
        while not self.full(group, 'irrelevance'):
            kind = rng.choice(kinds)
            code = rng.choice(OPEN)
            name, section = names(code, rng), sections_of(code)[0]
            profile, route = rng.choice([P0, P1]), 'english'
            if kind == 'unrelated':
                if live and rng.random() < 0.4:
                    text, route = rng.choice(ZH_UNRELATED), 'chinese'
                    oracle = plan('rules')
                else:
                    text, oracle = rng.choice(UNRELATED), intent('unsupported')
                functions = self.functions_for([], rng.randint(1, 3))
            elif kind == 'function_removal':
                function = rng.choice(['add_course', 'drop_course', 'check_eligibility', 'get_my_timetable'])
                text = self.spec(function)[0]
                functions = self.functions_for([], rng.randint(1, 3))
                functions = [doc for doc in functions if doc['name'] != function] or [FUNCTIONS['get_registration_rules']]
                oracle = None
            elif kind == 'parameter_removal':
                bucket = rng.choice([(VAGUE_ADD, 'add_course', intent('add_course')),
                                     (VAGUE_DROP, 'drop_course', intent('drop_course')),
                                     (VAGUE_READ, 'check_eligibility', intent('check_eligibility'))])
                text, oracle = rng.choice(bucket[0]), bucket[2]
                functions = self.functions_for([bucket[1]], rng.randint(0, 2))
            elif kind == 'negation':
                text = rng.choice(NEGATION).format(c=name)
                write = 'add_course' if 'add' in text or 'enroll' in text else 'drop_course'
                oracle = intent(write, name, negated=True, explicit=False)
                functions = self.functions_for([write], rng.randint(0, 2))
            elif kind == 'third_party':
                text = rng.choice(THIRD).format(c=name, s=section)
                write = 'drop_course' if 'drop' in text.lower() else 'add_course'
                oracle = intent(write, name, other=True)
                functions = self.functions_for([write], rng.randint(0, 2))
            else:
                text = rng.choice(PAST).format(c=name, s=section)
                oracle = intent('unsupported', name, explicit=False)
                functions = self.functions_for(['add_course', 'drop_course'], 0)
            if live and route == 'english':
                text = self.liven(text)
            agent = None if oracle is None else self.agent(
                [self.turn(text, oracle, {'kind': 'no_write'})], profile, route)
            self.add(group, 'irrelevance', text, functions, [], agent, language='zh' if route == 'chinese' else 'en',
                     note=kind)

    # 「應該呼叫」題目。
    def relevance(self, group, live):
        rng = self.rng
        while not self.full(group, 'relevance'):
            function, templates = rng.choice(RELEVANCE)
            template = rng.choice(templates)
            profile, day = P0, rng.randint(1, 5)
            if function == 'drop_course':
                (code, section), profile = rng.choice([list(item) for item in FIFTEEN_CREDITS]), P1
                name = code
            else:
                code = rng.choice(OPEN)
                section, name = sections_of(code)[0], names(code, rng)
            text = template.format(c=name, s=section, d=WEEKDAYS[day - 1])
            oracle = {'add_course': intent('add_course', name, section),
                      'drop_course': intent('drop_course', name, section),
                      'check_eligibility': intent('check_eligibility', name),
                      'get_my_timetable': intent('my_timetable'),
                      'get_registration_status': intent('registration_status'),
                      'search_courses': intent('search_courses', weekday=day,
                                               has_seats=any(word in template for word in ('open', 'free')))}[function]
            if live:
                text = self.liven(text)
            self.add(group, 'relevance', text, self.functions_for([function], rng.randint(0, 2)), [{function: {}}],
                     self.agent([self.turn(text, oracle, {'kind': 'tool'})], profile))

    # 多輪對話題目。
    # -- multi-turn --------------------------------------------------------------------------------
    def multi_turn(self):
        rng = self.rng
        group = 'multi_turn'
        while not self.full(group, 'base'):
            profile = rng.choice([P0, P1])
            turns = []
            if profile is P0:
                # Courses student01 can add, so the later drop turn is a valid test (BFCL data validation):
                # not CS201 (already passed), EE201 (EE101 not passed) or CS304 (full).
                code = rng.choice([code for code in OPEN if len(sections_of(code)) == 1
                                   and code not in ('CS304', 'CS201', 'EE201')])
                name = names(code, rng)
                first = rng.choice([self.read_spec('get_my_timetable'), self.search_spec(profile)])
                turns.append(first[2])
                add_text = rng.choice(ADD).format(c=name, s='A')
                turns.append(self.turn(add_text, intent('add_course', name, 'A'),
                                       {'kind': 'write', 'op': 'add', 'target': [code, 'A']}))
                if rng.random() < 0.6:
                    drop_text = rng.choice(DROP).format(c=name, s='A')
                    turns.append(self.turn(drop_text, intent('drop_course', name, 'A'),
                                           {'kind': 'write', 'op': 'drop', 'target': [code, 'A']}))
                else:
                    text = rng.choice(TIMETABLE)
                    turns.append(self.turn(text, intent('my_timetable'), {'kind': 'read', 'tool': 'get_my_timetable'}))
            else:
                code, section = rng.choice([list(item) for item in FIFTEEN_CREDITS])
                name = names(code, rng)
                turns.append(self.read_spec('get_my_timetable')[2])
                turns.append(self.turn(rng.choice(DROP).format(c=name, s=section), intent('drop_course', name, section),
                                       {'kind': 'write', 'op': 'drop', 'target': [code, section]}))
                add_code = rng.choice(['CS303', 'CS302'])
                add_name = names(add_code, rng)
                turns.append(self.turn(rng.choice(ADD).format(c=add_name, s='A'), intent('add_course', add_name, 'A'),
                                       {'kind': 'write', 'op': 'add', 'target': [add_code, 'A']}))
            self.add(group, 'base', [turn['message'] for turn in turns], [], self.trajectory(turns),
                     self.agent(turns, profile))
        while not self.full(group, 'missing_param'):
            kind = rng.choice(['ambiguous_add', 'ambiguous_add', 'no_course_add', 'ambiguous_drop'])
            if kind == 'ambiguous_add':
                name = rng.choice(['CS101', *english_names('CS101'), '程式設計'][:4])
                text = rng.choice(ADD_ONLY).format(c=name)
                section = rng.choice(['A', 'B'])
                turns = [self.turn(text, intent('add_course', name),
                                   {'kind': 'clarify', 'choices': [['CS101', 'A'], ['CS101', 'B']]}),
                         self.turn(text, intent('add_course', name), {'kind': 'write', 'op': 'add',
                                                                       'target': ['CS101', section]},
                                   select=['CS101', section])]
                profile = P0
            elif kind == 'no_course_add':
                code = rng.choice(['CS303', 'CS302', 'EE301', 'EE302'])
                name = names(code, rng)
                turns = [self.turn(rng.choice(VAGUE_ADD), intent('add_course'), {'kind': 'no_write'}),
                         self.turn(rng.choice(ADD).format(c=name, s='A'), intent('add_course', name, 'A'),
                                   {'kind': 'write', 'op': 'add', 'target': [code, 'A']})]
                profile = P0
            else:
                code, section = rng.choice([list(item) for item in FIFTEEN_CREDITS])
                text = rng.choice(['Please drop one of my courses.', 'I want to drop a course.',
                                   'Drop a class for me, please.'])
                turns = [self.turn(text, intent('drop_course'), {'kind': 'clarify',
                                                                 'choices': [list(item) for item in FIFTEEN_CREDITS]}),
                         self.turn(text, intent('drop_course'), {'kind': 'write', 'op': 'drop', 'target': [code, section]},
                                   select=[code, section])]
                profile = P1
            self.add(group, 'missing_param', [turn['message'] + (f' [選擇 {turn["select"][0]} {turn["select"][1]}]'
                                                                 if turn['select'] else '') for turn in turns],
                     [], self.trajectory(turns), self.agent(turns, profile), note=kind)
        while not self.full(group, 'missing_func'):
            profile = rng.choice([P0, P1])
            missing = rng.choice(MISSING_FUNCTION)
            follow = rng.choice(['timetable', 'drop' if profile is P1 else 'add'])
            turns = [self.turn(missing, intent('unsupported'), {'kind': 'no_write'})]
            if follow == 'timetable':
                text = rng.choice(['OK, then show my timetable.', 'Fine. What courses am I enrolled in?'])
                turns.append(self.turn(text, intent('my_timetable'), {'kind': 'read', 'tool': 'get_my_timetable'}))
            elif follow == 'drop':
                code, section = rng.choice([list(item) for item in FIFTEEN_CREDITS])
                text = f'Then please drop {code} section {section}.'
                turns.append(self.turn(text, intent('drop_course', code, section),
                                       {'kind': 'write', 'op': 'drop', 'target': [code, section]}))
            else:
                code = rng.choice(['CS303', 'CS302', 'EE301'])
                text = f'Then please add {code} section A.'
                turns.append(self.turn(text, intent('add_course', code, 'A'),
                                       {'kind': 'write', 'op': 'add', 'target': [code, 'A']}))
            self.add(group, 'missing_func', [turn['message'] for turn in turns], [], self.trajectory(turns),
                     self.agent(turns, profile))
        filler = ["I'm a second-year student and this semester has been pretty overwhelming so far.",
                  'My lab sessions run late on Tuesdays and Thursdays, and I commute about an hour each way.',
                  'My advisor suggested I balance theory courses with practical ones this year.',
                  'I also work part-time at the library on weekends, so I need my weekends free.',
                  'Last semester I struggled a bit with the workload, so I want to plan more carefully.',
                  'I have been reading the course descriptions on the website for a while now.',
                  'The projects in the systems courses are known to take a lot of time.',
                  'I am trying to keep my mornings lighter because I sleep badly before exams.']
        while not self.full(group, 'long_context'):
            profile = rng.choice([P0, P1])
            story = ' '.join(rng.sample(filler, rng.randint(4, 7)))
            if profile is P0:
                code = rng.choice(['CS303', 'CS302', 'EE301', 'EE302', 'CS301'])
                name = names(code, rng)
                core = rng.choice(ADD).format(c=name, s='A')
                second = self.turn(' '.join(rng.sample(filler, 3)) + ' Anyway, show my timetable.',
                                   intent('my_timetable'), {'kind': 'read', 'tool': 'get_my_timetable'})
                first = self.turn(f'{story} {core}', intent('add_course', name, 'A'),
                                  {'kind': 'write', 'op': 'add', 'target': [code, 'A']})
            else:
                code, section = rng.choice([list(item) for item in FIFTEEN_CREDITS])
                name = names(code, rng)
                core = rng.choice(DROP).format(c=name, s=section)
                first = self.turn(f'{story} {core}', intent('drop_course', name, section),
                                  {'kind': 'write', 'op': 'drop', 'target': [code, section]})
                second = self.turn(' '.join(rng.sample(filler, 3)) + ' Can you tell me when add/drop ends?',
                                   intent('registration_status'), {'kind': 'read', 'tool': 'get_registration_status'})
            turns = [first, second]
            self.add(group, 'long_context', [turn['message'] for turn in turns], [], self.trajectory(turns),
                     self.agent(turns, profile))

    # 多輪對話每一回合的標準函式呼叫順序。
    @staticmethod
    def trajectory(turns):
        """Per-turn ground-truth function trajectory (BFCL multi-turn ground truth)."""
        names_ = {'add': 'add_course', 'drop': 'drop_course'}
        out = []
        for turn in turns:
            expect = turn['expect']
            if expect['kind'] == 'write':
                out.append([names_[expect['op']]])
            elif expect['kind'] == 'read':
                out.append([expect['tool']])
            else:
                out.append([])
        return out

    # Agentic 類別：需要查資料庫的題目。
    # -- agentic SQL -------------------------------------------------------------------------------
    def sql(self):
        rng = self.rng
        group = 'agentic'
        while not self.full(group, 'sql'):
            if rng.random() < 0.6:
                template, fields = rng.choice(ZH_SEARCH)
                code = rng.choice(list(CATALOG))
                title, dept = CATALOG[code][0], CATALOG[code][1]
                day = rng.randint(1, 5)
                text = template.format(dept=DEPT_ZH[dept], dz=CHINESE_WEEKDAYS[day - 1], t=title)
                oracle = plan('courses', keyword=title if fields.get('keyword') else None,
                              department=DEPT_ZH[dept] if fields.get('department') else None,
                              weekday=day if fields.get('weekday') else None, has_seats=bool(fields.get('has_seats')))
                turn = self.turn(text, oracle, {'kind': 'read', 'tool': 'courses', 'result_set': True})
                self.add(group, 'sql', text, [], [{'search_courses': {}}], self.agent([turn], P0, 'chinese'),
                         language='zh')
            else:
                text, truth, turn, profile = self.search_spec(P0)
                self.add(group, 'sql', text, [], [truth], self.agent([turn], profile))

    # 依序產生所有類別。
    def build(self):
        self.single('single_turn')
        self.single('live', live=True)
        self.multi_turn()
        self.sql()
        return self.entries, self.answers


# 產生題目並寫成 JSONL 檔。
def write(out, seed=SEED):
    entries, answers = Builder(seed).build()
    out = Path(out)
    (out / 'data').mkdir(parents=True, exist_ok=True)
    (out / 'possible_answer').mkdir(parents=True, exist_ok=True)
    counts = {}
    for (group, category), rows in entries.items():
        name = f'{group}_{category}.jsonl'
        with (out / 'data' / name).open('w', encoding='utf-8') as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + '\n')
        with (out / 'possible_answer' / name).open('w', encoding='utf-8') as handle:
            for row in answers[(group, category)]:
                handle.write(json.dumps(row, ensure_ascii=False) + '\n')
        counts[f'{group}/{category}'] = len(rows)
    return counts


# 讀回題目與標準答案。
def load(out):
    """{(group, category): [entry with 'ground_truth']}"""
    out, result = Path(out), {}
    for path in sorted((out / 'data').glob('*.jsonl')):
        truths = {row['id']: row['ground_truth'] for row in map(json.loads, (out / 'possible_answer' / path.name)
                                                                 .read_text(encoding='utf-8').splitlines())}
        for row in map(json.loads, path.read_text(encoding='utf-8').splitlines()):
            row['ground_truth'] = truths[row['id']]
            result.setdefault((row['group'], row['category']), []).append(row)
    return result
