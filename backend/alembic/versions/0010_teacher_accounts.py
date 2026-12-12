"""Demo instructors are named teacher01-teacher04 and teach the whole three-university catalog.

Existing deployments keep their data: the four demo instructors (and their sign-ins) are renamed
only while they still carry the seeded names, every section of the nine catalog demo instructors
moves to teacher01-teacher04 by department, and the nine catalog sign-ins (teacher-ntu-ee, ...) are
deactivated. Their grades and audit events stay attributed to them; nothing is deleted.
"""
# 【Migration 0010】示範教師改名為 teacher01～teacher04，三校課庫的班別依系所改由這四位授課；
#   原本 9 個三校示範教師帳號（teacher-ntu-ee 等）停用，不刪除（保留成績與稽核紀錄的關聯）。

from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def uid(name):
    return str(uuid5(NAMESPACE_URL, 'ntust-course-demo/' + name))


# (instructor code, login, account name before 0010)
TEACHERS = (('chen', 'teacher01', '示範授課教師 01'), ('lin', 'teacher02', '示範授課教師 02'),
            ('wang', 'teacher03', '示範授課教師 03'), ('huang', 'teacher04', '示範授課教師 04'))
# Same mapping as app.cli.seed.CATALOG_TEACHERS: computer science to teacher01/02, electrical to teacher03/04.
CATALOG_TEACHERS = {
    'NTU-CS': 'chen', 'NTUST-CS': 'chen', 'NTNU-CS': 'lin',
    'NTU-EE': 'wang', 'NTU-ET': 'wang', 'NTUST-EE': 'wang',
    'NTU-TE': 'huang', 'NTNU-EE': 'huang', 'NTUST-ET': 'huang',
}
# 0005 named every demo instructor after the school of its department.
SCHOOL_NAME = '''(SELECT s.name || ' - 示範教師' FROM departments AS d JOIN schools AS s ON s.id = d.school_id
                  WHERE d.id = instructors.department_id)'''


def catalog_login(group):
    return 'teacher-' + group.lower()


def upgrade():
    bind = op.get_bind()
    for code, login, old_name in TEACHERS:
        bind.execute(sa.text(f'''
            UPDATE instructors SET name = :login
            WHERE id = CAST(:instructor_id AS uuid) AND name = {SCHOOL_NAME}
        '''), {'login': login, 'instructor_id': uid('teacher/' + code)})
        bind.execute(sa.text('''
            UPDATE users SET display_name = :login
            WHERE id = CAST(:user_id AS uuid) AND display_name = :old_name
        '''), {'login': login, 'user_id': uid('user/' + login), 'old_name': old_name})
    for group, code in CATALOG_TEACHERS.items():
        # Only when the target demo instructor exists (an unseeded database has neither).
        bind.execute(sa.text('''
            UPDATE sections SET instructor_id = CAST(:target AS uuid)
            WHERE instructor_id = CAST(:source AS uuid)
              AND EXISTS (SELECT 1 FROM instructors WHERE id = CAST(:target AS uuid))
        '''), {'target': uid('teacher/' + code), 'source': uid('teacher/' + group)})
        bind.execute(sa.text('''
            UPDATE users SET is_active = false
            WHERE id = CAST(:user_id AS uuid) AND role = 'INSTRUCTOR'
              AND NOT EXISTS (SELECT 1 FROM sections WHERE instructor_id = CAST(:source AS uuid))
        '''), {'user_id': uid('user/' + catalog_login(group)), 'source': uid('teacher/' + group)})


def downgrade():
    bind = op.get_bind()
    for group, code in CATALOG_TEACHERS.items():
        bind.execute(sa.text('''
            UPDATE users SET is_active = true WHERE id = CAST(:user_id AS uuid) AND role = 'INSTRUCTOR'
        '''), {'user_id': uid('user/' + catalog_login(group))})
        # Catalog course codes start with their group, e.g. NTU-EE-001.
        bind.execute(sa.text('''
            UPDATE sections SET instructor_id = CAST(:source AS uuid)
            FROM courses
            WHERE courses.id = sections.course_id AND courses.code LIKE :prefix
              AND sections.instructor_id = CAST(:target AS uuid)
              AND EXISTS (SELECT 1 FROM instructors WHERE id = CAST(:source AS uuid))
        '''), {'source': uid('teacher/' + group), 'target': uid('teacher/' + code), 'prefix': group + '-%'})
    for code, login, old_name in TEACHERS:
        bind.execute(sa.text(f'''
            UPDATE instructors SET name = COALESCE({SCHOOL_NAME}, name)
            WHERE id = CAST(:instructor_id AS uuid) AND name = :login
        '''), {'login': login, 'instructor_id': uid('teacher/' + code)})
        bind.execute(sa.text('''
            UPDATE users SET display_name = :old_name
            WHERE id = CAST(:user_id AS uuid) AND display_name = :login
        '''), {'login': login, 'user_id': uid('user/' + login), 'old_name': old_name})
