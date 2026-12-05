"""Performance statistics for the agents' local Llama inferences.

One row per english_intent / course_plan model call: the model server's timings and token
counts, the wall time the API waited, the model's memory as Ollama /api/ps reports it (total
size and the part in GPU VRAM; the remainder is in system RAM) and the API process's resident
memory. No message text, answer or user identifier is stored.
"""
# 【Migration 0007】新增 llm_inference_metrics 表：每次 Agent 推論的耗時、token 數與記憶體。

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

NON_NEGATIVE = ('client_ms', 'total_ms', 'load_ms', 'prompt_eval_ms', 'eval_ms', 'prompt_tokens',
                'cached_prompt_tokens', 'output_tokens', 'prompt_tps', 'output_tps', 'model_bytes',
                'vram_bytes', 'context_length', 'api_rss_bytes')


def upgrade():
    op.create_table(
        'llm_inference_metrics',
        sa.Column('id', UUID(as_uuid=False), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('purpose', sa.String(32), nullable=False),
        sa.Column('model', sa.String(255), nullable=False),
        sa.Column('api_style', sa.String(16), nullable=False),
        sa.Column('status', sa.String(64), nullable=False),
        *(sa.Column(name, sa.Integer) for name in ('client_ms', 'total_ms', 'load_ms', 'prompt_eval_ms', 'eval_ms',
                                                    'prompt_tokens', 'cached_prompt_tokens', 'output_tokens')),
        sa.Column('prompt_tps', sa.Numeric(10, 1)),
        sa.Column('output_tps', sa.Numeric(10, 1)),
        sa.Column('model_bytes', sa.BigInteger),
        sa.Column('vram_bytes', sa.BigInteger),
        sa.Column('context_length', sa.Integer),
        sa.Column('api_rss_bytes', sa.BigInteger),
        sa.CheckConstraint("purpose ~ '^[a-z_]{1,32}$'", name='ck_llm_metric_purpose'),
        sa.CheckConstraint(' AND '.join(f'COALESCE({name}, 0) >= 0' for name in NON_NEGATIVE),
                           name='ck_llm_metric_non_negative'),
        sa.CheckConstraint('vram_bytes IS NULL OR model_bytes IS NULL OR vram_bytes <= model_bytes',
                           name='ck_llm_metric_vram'),
    )
    op.create_index('ix_llm_metrics_occurred', 'llm_inference_metrics', ['occurred_at'])
    # The API inserts and the admin page reads; rows are never edited.
    op.execute('GRANT SELECT, INSERT ON llm_inference_metrics TO course_app')
    op.execute('REVOKE ALL ON llm_inference_metrics FROM course_public')


def downgrade():
    op.drop_table('llm_inference_metrics')
