"""Instructor rosters and grades (FR-25, FR-26, FR-27).

Every instructor can list all sections of a term and read any section's roster. Grades can only
be assigned or changed in the instructor's own sections: another teacher's section answers 403
(NOT_SECTION_INSTRUCTOR), and an enrollment outside the section is reported as not found (404).
Students whose initial registration still awaits allocation can be graded too (application_grades);
allocation moves an accepted student's score to the new enrollment in its own transaction.
Grade writes lock the term and section in share mode (allocation holds the term exclusively), then
take an exclusive lock on the enrollment or application row and, when present, its grade row.
"""
# 【檔案用途】授課教師功能：查學期所有班別與學生名單（每位老師都看得到全部課程）、登錄 / 修改成績（只限自己授課的班）。
# 【對應老師需求】T-06 查詢選課學生名單、T-07 新增 / 更新成績、T-12 權限分開（學生不能用教師功能；成績只由授課老師登錄）。
# 【呼叫者】api/instructor.py

from decimal import Decimal

from sqlalchemy import select, func

from ..core.errors import DomainError
from ..core.models import (Application, ApplicationGrade, Course, Enrollment, Grade, Instructor, Section, SectionMeeting, Student, Department, School,
                           User)
from .catalog import get_term
from .registration import audit, now

SCORE_STEP = Decimal('0.01')


# 取得該學期的一個班別（任何老師都可以查名單）；不在這個學期回 404。
def term_section(db, term_id, section_id, *, lock=False):
    stmt = select(Section).where(Section.id == section_id, Section.term_id == term_id)
    if lock:
        stmt = stmt.with_for_update(read=True)
    section = db.scalar(stmt.execution_options(populate_existing=True))
    if section is None:
        raise DomainError(404, 'SECTION_NOT_FOUND', '找不到此學期的這個班別。')
    return section


# 取得「這位老師自己教的」班別（登錄成績用）；別人的班回 403，只能查看名單、不能改成績。
def owned_section(db, instructor_id, term_id, section_id, *, lock=False):
    section = term_section(db, term_id, section_id, lock=lock)
    if section.instructor_id != instructor_id:
        raise DomainError(403, 'NOT_SECTION_INSTRUCTOR', '只能登錄或修改自己授課班別的成績。')
    return section


# 班別的摘要（課程、時段、授課老師、正式選課人數）；is_mine 表示是不是這位老師自己教的班。
def section_summaries(db, section_ids, instructor_id=None):
    if not section_ids:
        return []
    counts = (select(Enrollment.section_id, func.count().label('n'))
              .where(Enrollment.status == 'ENROLLED', Enrollment.section_id.in_(section_ids))
              .group_by(Enrollment.section_id).subquery())
    # 初選登記待分發的人數（還不是正式選課，分發錄取後才會進名單）。
    pending = (select(Application.section_id, func.count().label('n'))
               .where(Application.status == 'PENDING', Application.section_id.in_(section_ids))
               .group_by(Application.section_id).subquery())
    rows = db.execute(
        # 授課老師顯示登入帳號的名稱（示範資料中同校教師主檔同名，帳號名稱才分得出是誰）。
        select(Section, Course, Department, School, func.coalesce(counts.c.n, 0), func.coalesce(pending.c.n, 0),
               func.coalesce(User.display_name, Instructor.name))
        .join(Course, Course.id == Section.course_id)
        .outerjoin(Instructor, Instructor.id == Section.instructor_id)
        .outerjoin(User, User.id == Instructor.user_id)
        .join(Department, Department.id == Course.department_id)
        .join(School, School.id == Department.school_id)
        .outerjoin(counts, counts.c.section_id == Section.id)
        .outerjoin(pending, pending.c.section_id == Section.id)
        .where(Section.id.in_(section_ids))
        .order_by(Course.code, Section.section_no, Section.id)).all()
    meetings = {}
    for meeting in db.scalars(select(SectionMeeting).where(SectionMeeting.section_id.in_(section_ids))
                              .order_by(SectionMeeting.weekday, SectionMeeting.start_time)):
        meetings.setdefault(meeting.section_id, []).append({
            'weekday': meeting.weekday, 'start_time': meeting.start_time, 'end_time': meeting.end_time,
            'room': meeting.room})
    return [{'section_id': section.id, 'term_id': section.term_id, 'course_id': course.id, 'code': course.code,
             'title': course.title, 'section_no': section.section_no, 'credits': section.credits,
             'capacity': section.capacity, 'enrolled_count': enrolled, 'pending_count': waiting, 'school_name': school.name,
             'department_name': department.name, 'meetings': meetings.get(section.id, []),
             'instructor_name': instructor_name, 'is_mine': section.instructor_id == instructor_id}
            for section, course, department, school, enrolled, waiting, instructor_name in rows]


# 該學期的所有班別（每位老師都看得到全部課程）；自己授課的班排在最前面。
def teaching_sections(db, instructor_id, term_id):
    term = get_term(db, term_id)
    ids = list(db.scalars(select(Section.id).where(Section.term_id == term.id)))
    items = section_summaries(db, ids, instructor_id)
    items.sort(key=lambda item: not item['is_mine'])  # stable: keeps course-code order within each group
    return {'term_id': term.id, 'term_code': term.code, 'items': items, 'as_of': now(db)}


# 學生名單：本班所有「已選上」的學生（學號、姓名、目前成績）。任何老師都能查；can_grade 表示能不能改成績。
# pending_items 另列初選登記待分發的學生；授課老師也可先登錄成績，分發錄取時轉為正式選課的成績。
def roster(db, instructor_id, term_id, section_id):
    term = get_term(db, term_id)
    section = term_section(db, term.id, section_id)
    # One query reads active enrollments and their current score (NULL until graded).
    rows = db.execute(
        select(Enrollment.id, Student.student_no, Student.name, Grade.score, Grade.updated_at)
        .join(Student, Student.id == Enrollment.student_id)
        .outerjoin(Grade, Grade.enrollment_id == Enrollment.id)
        .where(Enrollment.section_id == section.id, Enrollment.term_id == term.id, Enrollment.status == 'ENROLLED')
        .order_by(Student.student_no)).all()
    waiting = db.execute(
        select(Application.id, Student.student_no, Student.name, Application.submitted_at, ApplicationGrade.score,
               ApplicationGrade.updated_at)
        .join(Student, Student.id == Application.student_id)
        .outerjoin(ApplicationGrade, ApplicationGrade.application_id == Application.id)
        .where(Application.section_id == section.id, Application.term_id == term.id, Application.status == 'PENDING')
        .order_by(Student.student_no)).all()
    return {'section': section_summaries(db, [section.id], instructor_id)[0],
            'can_grade': section.instructor_id == instructor_id,
            'items': [{'enrollment_id': enrollment_id, 'student_no': student_no, 'student_name': name,
                       'score': None if score is None else str(score), 'graded_at': graded_at}
                      for enrollment_id, student_no, name, score, graded_at in rows],
            'pending_items': [{'application_id': application_id, 'student_no': student_no, 'student_name': name,
                               'submitted_at': submitted_at, 'score': None if score is None else str(score),
                               'graded_at': graded_at}
                              for application_id, student_no, name, submitted_at, score, graded_at in waiting],
            'as_of': now(db)}


# 新增或修改正式選課學生的成績，寫入稽核紀錄；相同分數重送只回傳原成績。
def set_grade(db, user, term_id, section_id, enrollment_id, score):
    """Assign or update one current score; an identical resend returns the stored grade."""
    term = get_term(db, term_id, 'share')
    section = owned_section(db, user['instructor_id'], term.id, section_id, lock=True)
    enrollment = db.scalar(select(Enrollment).where(
        Enrollment.id == enrollment_id, Enrollment.section_id == section.id, Enrollment.term_id == term.id,
    ).with_for_update().execution_options(populate_existing=True))
    if enrollment is None or enrollment.status != 'ENROLLED':
        raise DomainError(404, 'ENROLLMENT_NOT_FOUND', '找不到此班別的有效選課學生。')
    return save_score(db, user, term, section, Grade, 'enrollment_id', enrollment.id, enrollment.student_id, score)


# 新增或修改初選登記、還在等待分發的學生的成績（分發錄取時轉為正式選課的成績）。
def set_pending_grade(db, user, term_id, section_id, application_id, score):
    """Grade a student whose initial registration in this section still awaits allocation."""
    term = get_term(db, term_id, 'share')
    section = owned_section(db, user['instructor_id'], term.id, section_id, lock=True)
    application = db.scalar(select(Application).where(
        Application.id == application_id, Application.section_id == section.id, Application.term_id == term.id,
    ).with_for_update().execution_options(populate_existing=True))
    if application is None or application.status != 'PENDING':
        raise DomainError(404, 'APPLICATION_NOT_FOUND', '找不到此班別待分發的初選登記，可能已分發或取消。')
    return save_score(db, user, term, section, ApplicationGrade, 'application_id', application.id,
                      application.student_id, score)


# 寫入一筆成績（grades 或 application_grades）並記錄稽核；分數相同時不變更。
def save_score(db, user, term, section, model, key, target_id, student_id, score):
    score = Decimal(score).quantize(SCORE_STEP)
    grade = db.scalar(select(model).where(getattr(model, key) == target_id).with_for_update()
                      .execution_options(populate_existing=True))
    previous = grade.score if grade else None
    if grade is not None and grade.score == score:
        return grade_dict(grade, key, changed=False)
    at = now(db)
    if grade is None:
        grade = model(**{key: target_id}, score=score, graded_by_user_id=user['id'], created_at=at, updated_at=at)
        db.add(grade)
    else:
        grade.score, grade.graded_by_user_id, grade.updated_at = score, user['id'], at
    db.flush()
    course = db.get(Course, section.course_id)
    audit(db, user['id'], term.id, 'GRADE_ASSIGNED' if previous is None else 'GRADE_UPDATED',
          'enrollment' if model is Grade else 'application', target_id,
          {'instructor_id': user['instructor_id'], 'section_id': section.id, 'course_code': course.code,
           'section_no': section.section_no, 'student_id': student_id,
           'previous_score': None if previous is None else str(previous), 'score': str(score)})
    return grade_dict(grade, key, changed=True)


# 成績的顯示資料（enrollment_id 或 application_id）。
def grade_dict(grade, key, *, changed):
    return {key: getattr(grade, key), 'score': str(grade.score), 'graded_at': grade.updated_at, 'changed': changed}
