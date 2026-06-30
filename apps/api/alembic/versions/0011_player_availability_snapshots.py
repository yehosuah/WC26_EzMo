"""player availability snapshots

Revision ID: 0011_player_availability
Revises: 0010_current_guardrails
Create Date: 2026-06-19 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0011_player_availability"
down_revision = "0010_current_guardrails"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "player_availability_snapshots",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("player_id", sa.String(length=128), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("match_id", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("severity", sa.String(length=32), nullable=True),
        sa.Column("expected_return_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(length=96), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_record_id", sa.String(length=160), nullable=True),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"]),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "match_id",
            "team_id",
            "player_id",
            "source",
            "source_record_id",
            "as_of",
            name="uq_player_availability_snapshot_identity",
        ),
    )
    op.create_index(
        "ix_player_availability_snapshots_match_as_of",
        "player_availability_snapshots",
        ["match_id", "as_of"],
    )
    op.create_index(
        "ix_player_availability_snapshots_player_as_of",
        "player_availability_snapshots",
        ["player_id", "as_of"],
    )
    op.create_index(
        "ix_player_availability_snapshots_team_as_of",
        "player_availability_snapshots",
        ["team_id", "as_of"],
    )
    op.create_index(
        op.f("ix_player_availability_snapshots_match_id"),
        "player_availability_snapshots",
        ["match_id"],
    )
    op.create_index(
        op.f("ix_player_availability_snapshots_player_id"),
        "player_availability_snapshots",
        ["player_id"],
    )
    op.create_index(
        op.f("ix_player_availability_snapshots_source"),
        "player_availability_snapshots",
        ["source"],
    )
    op.create_index(
        op.f("ix_player_availability_snapshots_source_record_id"),
        "player_availability_snapshots",
        ["source_record_id"],
    )
    op.create_index(
        op.f("ix_player_availability_snapshots_source_type"),
        "player_availability_snapshots",
        ["source_type"],
    )
    op.create_index(
        op.f("ix_player_availability_snapshots_status"),
        "player_availability_snapshots",
        ["status"],
    )
    op.create_index(
        op.f("ix_player_availability_snapshots_team_id"),
        "player_availability_snapshots",
        ["team_id"],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_player_availability_snapshots_team_id"),
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        op.f("ix_player_availability_snapshots_status"),
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        op.f("ix_player_availability_snapshots_source_type"),
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        op.f("ix_player_availability_snapshots_source_record_id"),
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        op.f("ix_player_availability_snapshots_source"),
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        op.f("ix_player_availability_snapshots_player_id"),
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        op.f("ix_player_availability_snapshots_match_id"),
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        "ix_player_availability_snapshots_team_as_of",
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        "ix_player_availability_snapshots_player_as_of",
        table_name="player_availability_snapshots",
    )
    op.drop_index(
        "ix_player_availability_snapshots_match_as_of",
        table_name="player_availability_snapshots",
    )
    op.drop_table("player_availability_snapshots")
