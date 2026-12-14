"""Initial registration limit: terms.initial_application_ratio.

Each section of a term accepts at most floor(capacity x ratio) pending initial registrations. NULL
keeps the earlier behaviour (no limit), so existing terms are unchanged until an administrator sets
a ratio. Seats are still decided at allocation; the ratio only stops further registrations.
"""
# 【Migration 0011】學期新增「初選登記人數上限倍數」：每班初選登記人數最多為「名額 × 倍數」（無條件捨去），
#   NULL 表示不限制（與先前相同），既有學期維持不限制，由管理員在「教務管理 → 選課時程」設定。

import sqlalchemy as sa
from alembic import op

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('terms', sa.Column('initial_application_ratio', sa.Numeric(3, 1), nullable=True))
    op.create_check_constraint(
        'ck_term_initial_application_ratio', 'terms',
        'initial_application_ratio IS NULL OR initial_application_ratio BETWEEN 1.0 AND 10.0')


def downgrade():
    op.drop_constraint('ck_term_initial_application_ratio', 'terms', type_='check')
    op.drop_column('terms', 'initial_application_ratio')
