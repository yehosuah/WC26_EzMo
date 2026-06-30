"""prediction current guardrails

Revision ID: 0010_current_guardrails
Revises: 0009_model_lifecycle_hardening
Create Date: 2026-06-19 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0010_current_guardrails"
down_revision = "0009_model_lifecycle_hardening"
branch_labels = None
depends_on = None


CURRENT_PREDICTION_INDEX = "uq_match_predictions_current_match_type"


def upgrade() -> None:
    op.execute(
        """
        WITH ranked_current_predictions AS (
            SELECT
                id,
                ROW_NUMBER() OVER (
                    PARTITION BY match_id, prediction_type
                    ORDER BY predicted_at DESC, id DESC
                ) AS current_rank
            FROM match_predictions
            WHERE status = 'current'
              AND prediction_type <> 'historical_backtest'
        )
        UPDATE match_predictions
        SET status = 'superseded'
        WHERE id IN (
            SELECT id
            FROM ranked_current_predictions
            WHERE current_rank > 1
        )
        """
    )
    op.create_index(
        CURRENT_PREDICTION_INDEX,
        "match_predictions",
        ["match_id", "prediction_type"],
        unique=True,
        postgresql_where=sa.text(
            "status = 'current' AND prediction_type <> 'historical_backtest'"
        ),
        sqlite_where=sa.text(
            "status = 'current' AND prediction_type != 'historical_backtest'"
        ),
    )


def downgrade() -> None:
    op.drop_index(CURRENT_PREDICTION_INDEX, table_name="match_predictions")
