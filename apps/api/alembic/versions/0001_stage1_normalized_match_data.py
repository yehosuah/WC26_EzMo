from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_stage1"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "competitions",
        sa.Column("id", sa.String(length=96), nullable=False),
        sa.Column("slug", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("country_code", sa.String(length=3), nullable=True),
        sa.Column("competition_type", sa.String(length=64), nullable=False),
        sa.Column("team_type", sa.String(length=64), nullable=False),
        sa.Column("has_neutral_sites", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_competitions_slug"), "competitions", ["slug"], unique=True)

    op.create_table(
        "teams",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("slug", sa.String(length=128), nullable=False),
        sa.Column("canonical_name", sa.String(length=255), nullable=False),
        sa.Column("country_code", sa.String(length=3), nullable=True),
        sa.Column("team_type", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug", "country_code", "team_type", name="uq_teams_slug_country_type"),
    )
    op.create_index(op.f("ix_teams_canonical_name"), "teams", ["canonical_name"], unique=False)
    op.create_index(op.f("ix_teams_slug"), "teams", ["slug"], unique=False)

    op.create_table(
        "source_entity_mappings",
        sa.Column("id", sa.String(length=160), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=False),
        sa.Column("source_key", sa.String(length=255), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("canonical_id", sa.String(length=128), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "entity_type", "source_key", name="uq_source_mapping_key"),
    )
    op.create_index(
        "ix_source_mapping_canonical",
        "source_entity_mappings",
        ["entity_type", "canonical_id"],
        unique=False,
    )

    op.create_table(
        "seasons",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("competition_id", sa.String(length=96), nullable=False),
        sa.Column("season_key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(["competition_id"], ["competitions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("competition_id", "season_key", name="uq_seasons_competition_key"),
    )

    op.create_table(
        "matches",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("source_match_id", sa.String(length=128), nullable=False),
        sa.Column("competition_id", sa.String(length=96), nullable=False),
        sa.Column("season_id", sa.String(length=128), nullable=False),
        sa.Column("home_team_id", sa.String(length=128), nullable=False),
        sa.Column("away_team_id", sa.String(length=128), nullable=False),
        sa.Column("kickoff_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stage", sa.String(length=128), nullable=True),
        sa.Column("round", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("home_score_ft", sa.Integer(), nullable=True),
        sa.Column("away_score_ft", sa.Integer(), nullable=True),
        sa.Column("target_wdl", sa.String(length=1), nullable=True),
        sa.Column("is_neutral_site", sa.Boolean(), nullable=False),
        sa.Column("venue_type", sa.String(length=32), nullable=False),
        sa.Column("venue_name", sa.String(length=255), nullable=True),
        sa.Column("venue_city", sa.String(length=128), nullable=True),
        sa.Column("venue_country_code", sa.String(length=3), nullable=True),
        sa.ForeignKeyConstraint(["away_team_id"], ["teams.id"]),
        sa.ForeignKeyConstraint(["competition_id"], ["competitions.id"]),
        sa.ForeignKeyConstraint(["home_team_id"], ["teams.id"]),
        sa.ForeignKeyConstraint(["season_id"], ["seasons.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "source_match_id", name="uq_matches_source_match"),
    )
    op.create_index("ix_matches_kickoff_at", "matches", ["kickoff_at"], unique=False)
    op.create_index(op.f("ix_matches_status"), "matches", ["status"], unique=False)
    op.create_index(op.f("ix_matches_target_wdl"), "matches", ["target_wdl"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_matches_target_wdl"), table_name="matches")
    op.drop_index(op.f("ix_matches_status"), table_name="matches")
    op.drop_index("ix_matches_kickoff_at", table_name="matches")
    op.drop_table("matches")
    op.drop_table("seasons")
    op.drop_index("ix_source_mapping_canonical", table_name="source_entity_mappings")
    op.drop_table("source_entity_mappings")
    op.drop_index(op.f("ix_teams_slug"), table_name="teams")
    op.drop_index(op.f("ix_teams_canonical_name"), table_name="teams")
    op.drop_table("teams")
    op.drop_index(op.f("ix_competitions_slug"), table_name="competitions")
    op.drop_table("competitions")
