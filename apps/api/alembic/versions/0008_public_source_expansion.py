"""public source expansion

Revision ID: 0008_public_source_expansion
Revises: 0007_job_history
Create Date: 2026-06-12 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0008_public_source_expansion"
down_revision = "0007_job_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "player_match_stats",
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.alter_column("player_match_stats", "metadata_json", server_default=None)


def downgrade() -> None:
    op.drop_column("player_match_stats", "metadata_json")
