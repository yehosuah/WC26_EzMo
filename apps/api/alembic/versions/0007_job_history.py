"""job history

Revision ID: 0007_job_history
Revises: 0006_backend_db_gap_surfaces
Create Date: 2026-06-11 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0007_job_history"
down_revision = "0006_backend_db_gap_surfaces"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_runs",
        sa.Column("task_id", sa.String(length=160), nullable=False),
        sa.Column("task_name", sa.String(length=128), nullable=False),
        sa.Column("action_key", sa.String(length=64), nullable=True),
        sa.Column("label", sa.String(length=96), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("args_json", sa.JSON(), nullable=False),
        sa.Column("kwargs_json", sa.JSON(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("triggered_by", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("task_id"),
    )
    op.create_index("ix_job_runs_action_key", "job_runs", ["action_key"], unique=False)
    op.create_index("ix_job_runs_action_enqueued", "job_runs", ["action_key", "enqueued_at"], unique=False)
    op.create_index("ix_job_runs_completed_at", "job_runs", ["completed_at"], unique=False)
    op.create_index("ix_job_runs_enqueued_at", "job_runs", ["enqueued_at"], unique=False)
    op.create_index("ix_job_runs_status", "job_runs", ["status"], unique=False)
    op.create_index("ix_job_runs_status_completed", "job_runs", ["status", "completed_at"], unique=False)
    op.create_index("ix_job_runs_task_enqueued", "job_runs", ["task_name", "enqueued_at"], unique=False)
    op.create_index("ix_job_runs_task_name", "job_runs", ["task_name"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_job_runs_task_name", table_name="job_runs")
    op.drop_index("ix_job_runs_task_enqueued", table_name="job_runs")
    op.drop_index("ix_job_runs_status_completed", table_name="job_runs")
    op.drop_index("ix_job_runs_status", table_name="job_runs")
    op.drop_index("ix_job_runs_enqueued_at", table_name="job_runs")
    op.drop_index("ix_job_runs_completed_at", table_name="job_runs")
    op.drop_index("ix_job_runs_action_enqueued", table_name="job_runs")
    op.drop_index("ix_job_runs_action_key", table_name="job_runs")
    op.drop_table("job_runs")
