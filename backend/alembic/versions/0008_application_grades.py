"""Grades for students whose initial registration still awaits allocation.

Instructors can grade a student in their own section before allocation. The score is kept per
application and, when allocation accepts the application, moved to the new enrollment's grade in
the same transaction. Rejected or cancelled applications keep their row but are not shown.
"""
# 【Migration 0008】新增 application_grades 表：初選待分發學生的成績，分發錄取時轉為正式選課成績。

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'application_grades',
        sa.Column('application_id', UUID(as_uuid=False), sa.ForeignKey('applications.id', ondelete='RESTRICT'),
                  primary_key=True),
        sa.Column('score', sa.Numeric(5, 2), nullable=False),
        sa.Column('graded_by_user_id', UUID(as_uuid=False), sa.ForeignKey('users.id', ondelete='RESTRICT'),
                  nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('score BETWEEN 0 AND 100', name='ck_application_grade_score'),
        sa.CheckConstraint('created_at <= updated_at', name='ck_application_grade_times'),
    )
    op.execute('GRANT SELECT, INSERT, UPDATE, DELETE ON application_grades TO course_app')
    op.execute('REVOKE ALL ON application_grades FROM course_public')


def downgrade():
    op.execute('''
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM application_grades) THEN
            RAISE EXCEPTION 'Grades for pending registrations exist. Restore a pre-upgrade backup to downgrade.';
          END IF;
        END $$
    ''')
    op.drop_table('application_grades')
