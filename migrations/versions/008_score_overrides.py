"""Reviewer score overrides — the human-in-the-loop feedback signal.

Revision ID: 008
Revises: 007
Create Date: 2026-05-20

Each row captures one human correction of a judge score on one dimension
of one trace. The `delta = human_score - judge_score` column is the
training signal we feed back into the judge prompt for iterative
calibration improvement (see otelmind/eval/feedback.py).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "008"
down_revision: str | None = "007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "score_overrides",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("dimension", sa.String(64), nullable=False),
        sa.Column("judge_score", sa.Float(), nullable=False),
        sa.Column("human_score", sa.Float(), nullable=False),
        # delta is a computed convenience — Postgres GENERATED ALWAYS keeps
        # it consistent without app-side recomputation.
        sa.Column(
            "delta",
            sa.Float(),
            sa.Computed("human_score - judge_score", persisted=True),
            nullable=False,
        ),
        sa.Column("reviewer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "applied_to_prompt",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_score_overrides_tenant_created",
        "score_overrides",
        ["tenant_id", "created_at"],
    )
    op.create_index(
        "ix_score_overrides_trace_id",
        "score_overrides",
        ["trace_id"],
    )
    op.create_index(
        "ix_score_overrides_dimension",
        "score_overrides",
        ["tenant_id", "dimension", "created_at"],
    )
    # High-|delta| overrides are the most useful as few-shot examples.
    op.create_index(
        "ix_score_overrides_unapplied",
        "score_overrides",
        ["tenant_id", "applied_to_prompt", "created_at"],
        postgresql_where=sa.text("applied_to_prompt = false"),
    )


def downgrade() -> None:
    op.drop_index("ix_score_overrides_unapplied", table_name="score_overrides")
    op.drop_index("ix_score_overrides_dimension", table_name="score_overrides")
    op.drop_index("ix_score_overrides_trace_id", table_name="score_overrides")
    op.drop_index("ix_score_overrides_tenant_created", table_name="score_overrides")
    op.drop_table("score_overrides")
