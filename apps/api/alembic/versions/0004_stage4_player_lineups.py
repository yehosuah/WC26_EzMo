from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_stage4"
down_revision = "0003_stage3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "players",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("slug", sa.String(length=128), nullable=False),
        sa.Column("canonical_name", sa.String(length=255), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=True),
        sa.Column("primary_position", sa.String(length=32), nullable=True),
        sa.Column("position_group", sa.String(length=32), nullable=False),
        sa.Column("country_code", sa.String(length=3), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug", "country_code", name="uq_players_slug_country"),
    )
    op.create_index(op.f("ix_players_canonical_name"), "players", ["canonical_name"], unique=False)
    op.create_index(op.f("ix_players_position_group"), "players", ["position_group"], unique=False)
    op.create_index(op.f("ix_players_slug"), "players", ["slug"], unique=False)

    op.create_table(
        "team_memberships",
        sa.Column("id", sa.String(length=180), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("player_id", sa.String(length=128), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("squad_status", sa.String(length=32), nullable=False),
        sa.Column("shirt_number", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_team_memberships_player_id"), "team_memberships", ["player_id"], unique=False)
    op.create_index("ix_team_memberships_player_as_of", "team_memberships", ["player_id", "as_of_date"], unique=False)
    op.create_index(op.f("ix_team_memberships_as_of_date"), "team_memberships", ["as_of_date"], unique=False)
    op.create_index(op.f("ix_team_memberships_team_id"), "team_memberships", ["team_id"], unique=False)
    op.create_index("ix_team_memberships_team_as_of", "team_memberships", ["team_id", "as_of_date"], unique=False)

    op.create_table(
        "player_values",
        sa.Column("id", sa.String(length=180), nullable=False),
        sa.Column("player_id", sa.String(length=128), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("market_value", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_player_values_as_of_date"), "player_values", ["as_of_date"], unique=False)
    op.create_index(op.f("ix_player_values_player_id"), "player_values", ["player_id"], unique=False)
    op.create_index("ix_player_values_player_as_of", "player_values", ["player_id", "as_of_date"], unique=False)
    op.create_index(op.f("ix_player_values_team_id"), "player_values", ["team_id"], unique=False)
    op.create_index("ix_player_values_team_as_of", "player_values", ["team_id", "as_of_date"], unique=False)

    op.create_table(
        "player_match_stats",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("match_id", sa.String(length=128), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("player_id", sa.String(length=128), nullable=False),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("position", sa.String(length=32), nullable=True),
        sa.Column("position_group", sa.String(length=32), nullable=False),
        sa.Column("is_starter", sa.Boolean(), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"]),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("match_id", "team_id", "player_id", name="uq_player_match_stats_player"),
    )
    op.create_index(op.f("ix_player_match_stats_as_of_date"), "player_match_stats", ["as_of_date"], unique=False)
    op.create_index(op.f("ix_player_match_stats_match_id"), "player_match_stats", ["match_id"], unique=False)
    op.create_index(op.f("ix_player_match_stats_player_id"), "player_match_stats", ["player_id"], unique=False)
    op.create_index("ix_player_match_stats_player_as_of", "player_match_stats", ["player_id", "as_of_date"], unique=False)
    op.create_index(op.f("ix_player_match_stats_position_group"), "player_match_stats", ["position_group"], unique=False)
    op.create_index(op.f("ix_player_match_stats_team_id"), "player_match_stats", ["team_id"], unique=False)
    op.create_index("ix_player_match_stats_team_as_of", "player_match_stats", ["team_id", "as_of_date"], unique=False)

    op.create_table(
        "lineups",
        sa.Column("id", sa.String(length=180), nullable=False),
        sa.Column("match_id", sa.String(length=128), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("formation", sa.String(length=32), nullable=True),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_lineups_as_of_date"), "lineups", ["as_of_date"], unique=False)
    op.create_index(op.f("ix_lineups_match_id"), "lineups", ["match_id"], unique=False)
    op.create_index("ix_lineups_match_team_as_of", "lineups", ["match_id", "team_id", "as_of_date"], unique=False)
    op.create_index(op.f("ix_lineups_status"), "lineups", ["status"], unique=False)
    op.create_index(op.f("ix_lineups_team_id"), "lineups", ["team_id"], unique=False)

    op.create_table(
        "lineup_feature_snapshots",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("match_prediction_id", sa.String(length=180), nullable=False),
        sa.Column("match_id", sa.String(length=128), nullable=False),
        sa.Column("prediction_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("home_status", sa.String(length=32), nullable=False),
        sa.Column("away_status", sa.String(length=32), nullable=False),
        sa.Column("home_formation", sa.String(length=32), nullable=True),
        sa.Column("away_formation", sa.String(length=32), nullable=True),
        sa.Column("expected_xi_value_home", sa.Float(), nullable=False),
        sa.Column("expected_xi_value_away", sa.Float(), nullable=False),
        sa.Column("xi_value_diff", sa.Float(), nullable=False),
        sa.Column("attack_value_vs_defense_diff", sa.Float(), nullable=False),
        sa.Column("midfield_value_diff", sa.Float(), nullable=False),
        sa.Column("gk_value_diff", sa.Float(), nullable=False),
        sa.Column("expected_missing_value_home", sa.Float(), nullable=False),
        sa.Column("expected_missing_value_away", sa.Float(), nullable=False),
        sa.Column("lineup_certainty_home", sa.Float(), nullable=False),
        sa.Column("lineup_certainty_away", sa.Float(), nullable=False),
        sa.Column("lineup_certainty_diff", sa.Float(), nullable=False),
        sa.Column("features_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"]),
        sa.ForeignKeyConstraint(["match_prediction_id"], ["match_predictions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("match_prediction_id", name="uq_lineup_feature_snapshot_prediction"),
    )
    op.create_index(op.f("ix_lineup_feature_snapshots_match_id"), "lineup_feature_snapshots", ["match_id"], unique=False)
    op.create_index(
        "ix_lineup_feature_snapshots_match_prediction_time",
        "lineup_feature_snapshots",
        ["match_id", "prediction_time_utc"],
        unique=False,
    )
    op.create_index(op.f("ix_lineup_feature_snapshots_match_prediction_id"), "lineup_feature_snapshots", ["match_prediction_id"], unique=False)

    op.create_table(
        "lineup_players",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("lineup_id", sa.String(length=180), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("player_id", sa.String(length=128), nullable=False),
        sa.Column("is_starter", sa.Boolean(), nullable=False),
        sa.Column("position", sa.String(length=32), nullable=True),
        sa.Column("position_group", sa.String(length=32), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["lineup_id"], ["lineups.id"]),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_lineup_players_is_starter"), "lineup_players", ["is_starter"], unique=False)
    op.create_index(op.f("ix_lineup_players_lineup_id"), "lineup_players", ["lineup_id"], unique=False)
    op.create_index("ix_lineup_players_lineup_starter", "lineup_players", ["lineup_id", "is_starter"], unique=False)
    op.create_index(op.f("ix_lineup_players_player_id"), "lineup_players", ["player_id"], unique=False)
    op.create_index(op.f("ix_lineup_players_position_group"), "lineup_players", ["position_group"], unique=False)
    op.create_index(op.f("ix_lineup_players_team_id"), "lineup_players", ["team_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_lineup_players_team_id"), table_name="lineup_players")
    op.drop_index(op.f("ix_lineup_players_position_group"), table_name="lineup_players")
    op.drop_index(op.f("ix_lineup_players_player_id"), table_name="lineup_players")
    op.drop_index("ix_lineup_players_lineup_starter", table_name="lineup_players")
    op.drop_index(op.f("ix_lineup_players_lineup_id"), table_name="lineup_players")
    op.drop_index(op.f("ix_lineup_players_is_starter"), table_name="lineup_players")
    op.drop_table("lineup_players")
    op.drop_index(op.f("ix_lineup_feature_snapshots_match_prediction_id"), table_name="lineup_feature_snapshots")
    op.drop_index("ix_lineup_feature_snapshots_match_prediction_time", table_name="lineup_feature_snapshots")
    op.drop_index(op.f("ix_lineup_feature_snapshots_match_id"), table_name="lineup_feature_snapshots")
    op.drop_table("lineup_feature_snapshots")
    op.drop_index(op.f("ix_lineups_team_id"), table_name="lineups")
    op.drop_index(op.f("ix_lineups_status"), table_name="lineups")
    op.drop_index("ix_lineups_match_team_as_of", table_name="lineups")
    op.drop_index(op.f("ix_lineups_match_id"), table_name="lineups")
    op.drop_index(op.f("ix_lineups_as_of_date"), table_name="lineups")
    op.drop_table("lineups")
    op.drop_index("ix_player_match_stats_team_as_of", table_name="player_match_stats")
    op.drop_index(op.f("ix_player_match_stats_team_id"), table_name="player_match_stats")
    op.drop_index(op.f("ix_player_match_stats_position_group"), table_name="player_match_stats")
    op.drop_index("ix_player_match_stats_player_as_of", table_name="player_match_stats")
    op.drop_index(op.f("ix_player_match_stats_player_id"), table_name="player_match_stats")
    op.drop_index(op.f("ix_player_match_stats_match_id"), table_name="player_match_stats")
    op.drop_index(op.f("ix_player_match_stats_as_of_date"), table_name="player_match_stats")
    op.drop_table("player_match_stats")
    op.drop_index("ix_player_values_team_as_of", table_name="player_values")
    op.drop_index(op.f("ix_player_values_team_id"), table_name="player_values")
    op.drop_index("ix_player_values_player_as_of", table_name="player_values")
    op.drop_index(op.f("ix_player_values_player_id"), table_name="player_values")
    op.drop_index(op.f("ix_player_values_as_of_date"), table_name="player_values")
    op.drop_table("player_values")
    op.drop_index("ix_team_memberships_team_as_of", table_name="team_memberships")
    op.drop_index(op.f("ix_team_memberships_team_id"), table_name="team_memberships")
    op.drop_index(op.f("ix_team_memberships_as_of_date"), table_name="team_memberships")
    op.drop_index("ix_team_memberships_player_as_of", table_name="team_memberships")
    op.drop_index(op.f("ix_team_memberships_player_id"), table_name="team_memberships")
    op.drop_table("team_memberships")
    op.drop_index(op.f("ix_players_slug"), table_name="players")
    op.drop_index(op.f("ix_players_position_group"), table_name="players")
    op.drop_index(op.f("ix_players_canonical_name"), table_name="players")
    op.drop_table("players")
