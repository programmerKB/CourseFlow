"""Login alert emails: notification_outbox.term_id becomes nullable.

A LOGIN_ALERT notice belongs to an account, not to a term, so its outbox row has no term. The
existing table, worker, retries and retry-failed are reused instead of adding a second outbox:
one queue keeps the delivery, lease and retry rules in one place.
"""
# 【Migration 0009】notification_outbox.term_id 改為可為 NULL，供不屬於學期的登入通知（LOGIN_ALERT）使用；
#   另建登入通知依收件人的部分索引（重複登入與每小時上限檢查）。

import sqlalchemy as sa
from alembic import op

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column('notification_outbox', 'term_id', nullable=True)
    # Each login checks the account's recent alerts (repeat device and hourly limit).
    op.create_index('ix_outbox_login_alert_recipient', 'notification_outbox', ['recipient_user_id'],
                    postgresql_where=sa.text("type = 'LOGIN_ALERT'"))


def downgrade():
    op.execute('''
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM notification_outbox WHERE term_id IS NULL) THEN
            RAISE EXCEPTION 'Login alerts exist. Restore a pre-upgrade backup to downgrade.';
          END IF;
        END $$
    ''')
    op.drop_index('ix_outbox_login_alert_recipient', 'notification_outbox')
    op.alter_column('notification_outbox', 'term_id', nullable=False)
