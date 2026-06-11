from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_stage2"
down_revision = "0001_stage1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "prediction_runs",
        sa.Column("id", sa.String(length=160), nullable=False),
        sa.Column("model_version", sa.String(length=96), nullable=False),
        sa.Column("feature_version", sa.String(length=128), nullable=False),
        sa.Column("calibration_version", sa.String(length=128), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_prediction_runs_status"), "prediction_runs", ["status"], unique=False)

    op.create_table(
        "match_predictions",
        sa.Column("id", sa.String(length=180), nullable=False),
        sa.Column("match_id", sa.String(length=128), nullable=False),
        sa.Column("prediction_run_id", sa.String(length=160), nullable=False),
        sa.Column("model_version", sa.String(length=96), nullable=False),
        sa.Column("feature_version", sa.String(length=128), nullable=False),
        sa.Column("calibration_version", sa.String(length=128), nullable=False),
        sa.Column("predicted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("prediction_type", sa.String(length=32), nullable=False),
        sa.Column("p_home", sa.Float(), nullable=False),
        sa.Column("p_draw", sa.Float(), nullable=False),
        sa.Column("p_away", sa.Float(), nullable=False),
        sa.Column("predicted_class", sa.String(length=1), nullable=False),
        sa.Column("confidence", sa.String(length=16), nullable=False),
        sa.Column("entropy", sa.Float(), nullable=False),
        sa.Column("is_calibrated", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("result_wdl", sa.String(length=1), nullable=True),
        sa.Column("log_loss", sa.Float(), nullable=True),
        sa.Column("brier_score", sa.Float(), nullable=True),
        sa.Column("ranked_probability_score", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"]),
        sa.ForeignKeyConstraint(["prediction_run_id"], ["prediction_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_match_predictions_match_predicted", "match_predictions", ["match_id", "predicted_at"], unique=False)
    op.create_index(op.f("ix_match_predictions_match_id"), "match_predictions", ["match_id"], unique=False)
    op.create_index(op.f("ix_match_predictions_predicted_at"), "match_predictions", ["predicted_at"], unique=False)
    op.create_index(op.f("ix_match_predictions_prediction_run_id"), "match_predictions", ["prediction_run_id"], unique=False)
    op.create_index(op.f("ix_match_predictions_status"), "match_predictions", ["status"], unique=False)

    op.create_table(
        "prediction_components",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("match_prediction_id", sa.String(length=180), nullable=False),
        sa.Column("component_name", sa.String(length=96), nullable=False),
        sa.Column("p_home", sa.Float(), nullable=False),
        sa.Column("p_draw", sa.Float(), nullable=False),
        sa.Column("p_away", sa.Float(), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("impact_home", sa.Float(), nullable=False),
        sa.Column("impact_draw", sa.Float(), nullable=False),
        sa.Column("impact_away", sa.Float(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["match_prediction_id"], ["match_predictions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_prediction_components_prediction", "prediction_components", ["match_prediction_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_prediction_components_prediction", table_name="prediction_components")
    op.drop_table("prediction_components")
    op.drop_index(op.f("ix_match_predictions_status"), table_name="match_predictions")
    op.drop_index(op.f("ix_match_predictions_prediction_run_id"), table_name="match_predictions")
    op.drop_index(op.f("ix_match_predictions_predicted_at"), table_name="match_predictions")
    op.drop_index(op.f("ix_match_predictions_match_id"), table_name="match_predictions")
    op.drop_index("ix_match_predictions_match_predicted", table_name="match_predictions")
    op.drop_table("match_predictions")
    op.drop_index(op.f("ix_prediction_runs_status"), table_name="prediction_runs")
    op.drop_table("prediction_runs")
