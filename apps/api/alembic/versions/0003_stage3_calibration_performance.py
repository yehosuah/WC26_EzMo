from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_stage3"
down_revision = "0002_stage2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "calibration_runs",
        sa.Column("id", sa.String(length=180), nullable=False),
        sa.Column("calibration_version", sa.String(length=128), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("window_size", sa.Integer(), nullable=False),
        sa.Column("min_samples", sa.Integer(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("warning", sa.String(length=128), nullable=True),
        sa.Column("parameters_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_calibration_runs_calibration_version"), "calibration_runs", ["calibration_version"], unique=False)
    op.create_index(op.f("ix_calibration_runs_status"), "calibration_runs", ["status"], unique=False)

    op.create_table(
        "model_metrics",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("model_key", sa.String(length=64), nullable=False),
        sa.Column("model_version", sa.String(length=96), nullable=False),
        sa.Column("calibration_version", sa.String(length=128), nullable=False),
        sa.Column("metric_name", sa.String(length=96), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("dimensions_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_model_metrics_metric_name"), "model_metrics", ["metric_name"], unique=False)
    op.create_index(op.f("ix_model_metrics_model_key"), "model_metrics", ["model_key"], unique=False)
    op.create_index("ix_model_metrics_model_window", "model_metrics", ["model_key", "window_start", "window_end"], unique=False)

    op.create_table(
        "model_alerts",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("alert_type", sa.String(length=96), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("model_key", sa.String(length=64), nullable=False),
        sa.Column("metric_name", sa.String(length=96), nullable=True),
        sa.Column("metric_value", sa.Float(), nullable=True),
        sa.Column("threshold", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_model_alerts_alert_type"), "model_alerts", ["alert_type"], unique=False)
    op.create_index(op.f("ix_model_alerts_model_key"), "model_alerts", ["model_key"], unique=False)
    op.create_index(op.f("ix_model_alerts_severity"), "model_alerts", ["severity"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_model_alerts_severity"), table_name="model_alerts")
    op.drop_index(op.f("ix_model_alerts_model_key"), table_name="model_alerts")
    op.drop_index(op.f("ix_model_alerts_alert_type"), table_name="model_alerts")
    op.drop_table("model_alerts")
    op.drop_index("ix_model_metrics_model_window", table_name="model_metrics")
    op.drop_index(op.f("ix_model_metrics_model_key"), table_name="model_metrics")
    op.drop_index(op.f("ix_model_metrics_metric_name"), table_name="model_metrics")
    op.drop_table("model_metrics")
    op.drop_index(op.f("ix_calibration_runs_status"), table_name="calibration_runs")
    op.drop_index(op.f("ix_calibration_runs_calibration_version"), table_name="calibration_runs")
    op.drop_table("calibration_runs")
