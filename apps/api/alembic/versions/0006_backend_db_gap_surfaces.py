"""backend db gap surfaces

Revision ID: 0006_backend_db_gap_surfaces
Revises: 0005_stage5
Create Date: 2026-06-06 00:00:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0006_backend_db_gap_surfaces"
down_revision = "0005_stage5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("match_predictions", sa.Column("raw_p_home", sa.Float(), nullable=True))
    op.add_column("match_predictions", sa.Column("raw_p_draw", sa.Float(), nullable=True))
    op.add_column("match_predictions", sa.Column("raw_p_away", sa.Float(), nullable=True))
    op.execute("UPDATE match_predictions SET raw_p_home = p_home, raw_p_draw = p_draw, raw_p_away = p_away")
    op.alter_column("match_predictions", "raw_p_home", nullable=False)
    op.alter_column("match_predictions", "raw_p_draw", nullable=False)
    op.alter_column("match_predictions", "raw_p_away", nullable=False)

    op.create_table(
        "tournament_stages",
        sa.Column("id", sa.String(length=160), nullable=False),
        sa.Column("competition_id", sa.String(length=96), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("stage_type", sa.String(length=32), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["competition_id"], ["competitions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("competition_id", "name", name="uq_tournament_stages_competition_name"),
    )
    op.create_index("ix_tournament_stages_competition_id", "tournament_stages", ["competition_id"], unique=False)
    op.create_index("ix_tournament_stages_competition_order", "tournament_stages", ["competition_id", "sort_order"], unique=False)

    op.create_table(
        "tournament_rounds",
        sa.Column("id", sa.String(length=180), nullable=False),
        sa.Column("competition_id", sa.String(length=96), nullable=False),
        sa.Column("stage_id", sa.String(length=160), nullable=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["competition_id"], ["competitions.id"]),
        sa.ForeignKeyConstraint(["stage_id"], ["tournament_stages.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("competition_id", "stage_id", "name", name="uq_tournament_rounds_scope_name"),
    )
    op.create_index("ix_tournament_rounds_competition_id", "tournament_rounds", ["competition_id"], unique=False)
    op.create_index("ix_tournament_rounds_stage_id", "tournament_rounds", ["stage_id"], unique=False)
    op.create_index("ix_tournament_rounds_competition_order", "tournament_rounds", ["competition_id", "sort_order"], unique=False)

    op.create_table(
        "tournament_groups",
        sa.Column("id", sa.String(length=180), nullable=False),
        sa.Column("competition_id", sa.String(length=96), nullable=False),
        sa.Column("stage_id", sa.String(length=160), nullable=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["competition_id"], ["competitions.id"]),
        sa.ForeignKeyConstraint(["stage_id"], ["tournament_stages.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("competition_id", "stage_id", "name", name="uq_tournament_groups_scope_name"),
    )
    op.create_index("ix_tournament_groups_competition_id", "tournament_groups", ["competition_id"], unique=False)
    op.create_index("ix_tournament_groups_stage_id", "tournament_groups", ["stage_id"], unique=False)
    op.create_index("ix_tournament_groups_competition_order", "tournament_groups", ["competition_id", "sort_order"], unique=False)

    op.create_table(
        "team_ratings",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rating_type", sa.String(length=64), nullable=False),
        sa.Column("rating_value", sa.Float(), nullable=False),
        sa.Column("uncertainty", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("model_version", sa.String(length=96), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_team_ratings_team_id", "team_ratings", ["team_id"], unique=False)
    op.create_index("ix_team_ratings_as_of_date", "team_ratings", ["as_of_date"], unique=False)
    op.create_index("ix_team_ratings_team_type_as_of", "team_ratings", ["team_id", "rating_type", "as_of_date"], unique=False)

    op.create_table(
        "player_ratings",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("player_id", sa.String(length=128), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=True),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rating_type", sa.String(length=64), nullable=False),
        sa.Column("rating_value", sa.Float(), nullable=False),
        sa.Column("uncertainty", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("model_version", sa.String(length=96), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_player_ratings_player_id", "player_ratings", ["player_id"], unique=False)
    op.create_index("ix_player_ratings_team_id", "player_ratings", ["team_id"], unique=False)
    op.create_index("ix_player_ratings_as_of_date", "player_ratings", ["as_of_date"], unique=False)
    op.create_index("ix_player_ratings_player_type_as_of", "player_ratings", ["player_id", "rating_type", "as_of_date"], unique=False)

    op.create_table(
        "team_match_stats",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("match_id", sa.String(length=128), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("shots", sa.Float(), nullable=True),
        sa.Column("shots_on_target", sa.Float(), nullable=True),
        sa.Column("xg", sa.Float(), nullable=True),
        sa.Column("possession", sa.Float(), nullable=True),
        sa.Column("crosses", sa.Float(), nullable=True),
        sa.Column("long_balls", sa.Float(), nullable=True),
        sa.Column("set_piece_xg", sa.Float(), nullable=True),
        sa.Column("pressing_proxy", sa.Float(), nullable=True),
        sa.Column("fouls", sa.Float(), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("match_id", "team_id", "source", name="uq_team_match_stats_source"),
    )
    op.create_index("ix_team_match_stats_match_id", "team_match_stats", ["match_id"], unique=False)
    op.create_index("ix_team_match_stats_team_id", "team_match_stats", ["team_id"], unique=False)
    op.create_index("ix_team_match_stats_as_of_date", "team_match_stats", ["as_of_date"], unique=False)
    op.create_index("ix_team_match_stats_team_as_of", "team_match_stats", ["team_id", "as_of_date"], unique=False)

    op.create_table(
        "standings_snapshots",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("competition_id", sa.String(length=96), nullable=False),
        sa.Column("season_id", sa.String(length=128), nullable=True),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stage", sa.String(length=128), nullable=True),
        sa.Column("round", sa.String(length=128), nullable=True),
        sa.Column("played", sa.Integer(), nullable=False),
        sa.Column("won", sa.Integer(), nullable=False),
        sa.Column("drawn", sa.Integer(), nullable=False),
        sa.Column("lost", sa.Integer(), nullable=False),
        sa.Column("goals_for", sa.Integer(), nullable=False),
        sa.Column("goals_against", sa.Integer(), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["competition_id"], ["competitions.id"]),
        sa.ForeignKeyConstraint(["season_id"], ["seasons.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_standings_snapshots_competition_id", "standings_snapshots", ["competition_id"], unique=False)
    op.create_index("ix_standings_snapshots_season_id", "standings_snapshots", ["season_id"], unique=False)
    op.create_index("ix_standings_snapshots_team_id", "standings_snapshots", ["team_id"], unique=False)
    op.create_index("ix_standings_snapshots_as_of_date", "standings_snapshots", ["as_of_date"], unique=False)
    op.create_index("ix_standings_snapshots_competition_as_of", "standings_snapshots", ["competition_id", "as_of_date"], unique=False)
    op.create_index("ix_standings_snapshots_team_as_of", "standings_snapshots", ["team_id", "as_of_date"], unique=False)

    op.create_table(
        "chemistry_edges",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("team_id", sa.String(length=128), nullable=False),
        sa.Column("player_a_id", sa.String(length=128), nullable=False),
        sa.Column("player_b_id", sa.String(length=128), nullable=False),
        sa.Column("edge_type", sa.String(length=32), nullable=False),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutes_together", sa.Integer(), nullable=False),
        sa.Column("co_starts", sa.Integer(), nullable=False),
        sa.Column("shared_matches", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("certainty", sa.Float(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.ForeignKeyConstraint(["player_a_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["player_b_id"], ["players.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_chemistry_edges_team_id", "chemistry_edges", ["team_id"], unique=False)
    op.create_index("ix_chemistry_edges_player_a_id", "chemistry_edges", ["player_a_id"], unique=False)
    op.create_index("ix_chemistry_edges_player_b_id", "chemistry_edges", ["player_b_id"], unique=False)
    op.create_index("ix_chemistry_edges_as_of_date", "chemistry_edges", ["as_of_date"], unique=False)
    op.create_index("ix_chemistry_edges_team_as_of", "chemistry_edges", ["team_id", "as_of_date"], unique=False)
    op.create_index("ix_chemistry_edges_players", "chemistry_edges", ["player_a_id", "player_b_id"], unique=False)

    op.create_table(
        "external_consensus_snapshots",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("match_id", sa.String(length=128), nullable=False),
        sa.Column("as_of_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=False),
        sa.Column("p_home", sa.Float(), nullable=False),
        sa.Column("p_draw", sa.Float(), nullable=False),
        sa.Column("p_away", sa.Float(), nullable=False),
        sa.Column("consensus_entropy", sa.Float(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_external_consensus_snapshots_match_id", "external_consensus_snapshots", ["match_id"], unique=False)
    op.create_index("ix_external_consensus_snapshots_as_of_date", "external_consensus_snapshots", ["as_of_date"], unique=False)
    op.create_index("ix_external_consensus_match_as_of", "external_consensus_snapshots", ["match_id", "as_of_date"], unique=False)

    op.create_table(
        "source_sync_runs",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("source_key", sa.String(length=96), nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("records_seen", sa.Integer(), nullable=False),
        sa.Column("records_created", sa.Integer(), nullable=False),
        sa.Column("records_updated", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_source_sync_runs_source_key", "source_sync_runs", ["source_key"], unique=False)
    op.create_index("ix_source_sync_runs_status", "source_sync_runs", ["status"], unique=False)
    op.create_index("ix_source_sync_runs_source_started", "source_sync_runs", ["source_key", "started_at"], unique=False)

    op.create_table(
        "data_quality_issues",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("issue_type", sa.String(length=96), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=96), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=True),
        sa.Column("entity_id", sa.String(length=160), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_data_quality_issues_issue_type", "data_quality_issues", ["issue_type"], unique=False)
    op.create_index("ix_data_quality_issues_status", "data_quality_issues", ["status"], unique=False)
    op.create_index("ix_data_quality_issues_severity", "data_quality_issues", ["severity"], unique=False)
    op.create_index("ix_data_quality_issues_code", "data_quality_issues", ["code"], unique=False)
    op.create_index("ix_data_quality_issues_status_severity", "data_quality_issues", ["status", "severity"], unique=False)
    op.create_index("ix_data_quality_issues_entity", "data_quality_issues", ["entity_type", "entity_id"], unique=False)

    op.create_table(
        "model_artifacts",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("model_key", sa.String(length=64), nullable=False),
        sa.Column("model_version", sa.String(length=96), nullable=False),
        sa.Column("artifact_type", sa.String(length=64), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_model_artifacts_model_key", "model_artifacts", ["model_key"], unique=False)
    op.create_index("ix_model_artifacts_key_version", "model_artifacts", ["model_key", "model_version"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_model_artifacts_key_version", table_name="model_artifacts")
    op.drop_index("ix_model_artifacts_model_key", table_name="model_artifacts")
    op.drop_table("model_artifacts")

    op.drop_index("ix_data_quality_issues_entity", table_name="data_quality_issues")
    op.drop_index("ix_data_quality_issues_status_severity", table_name="data_quality_issues")
    op.drop_index("ix_data_quality_issues_code", table_name="data_quality_issues")
    op.drop_index("ix_data_quality_issues_severity", table_name="data_quality_issues")
    op.drop_index("ix_data_quality_issues_status", table_name="data_quality_issues")
    op.drop_index("ix_data_quality_issues_issue_type", table_name="data_quality_issues")
    op.drop_table("data_quality_issues")

    op.drop_index("ix_source_sync_runs_source_started", table_name="source_sync_runs")
    op.drop_index("ix_source_sync_runs_status", table_name="source_sync_runs")
    op.drop_index("ix_source_sync_runs_source_key", table_name="source_sync_runs")
    op.drop_table("source_sync_runs")

    op.drop_index("ix_external_consensus_match_as_of", table_name="external_consensus_snapshots")
    op.drop_index("ix_external_consensus_snapshots_as_of_date", table_name="external_consensus_snapshots")
    op.drop_index("ix_external_consensus_snapshots_match_id", table_name="external_consensus_snapshots")
    op.drop_table("external_consensus_snapshots")

    op.drop_index("ix_chemistry_edges_players", table_name="chemistry_edges")
    op.drop_index("ix_chemistry_edges_team_as_of", table_name="chemistry_edges")
    op.drop_index("ix_chemistry_edges_as_of_date", table_name="chemistry_edges")
    op.drop_index("ix_chemistry_edges_player_b_id", table_name="chemistry_edges")
    op.drop_index("ix_chemistry_edges_player_a_id", table_name="chemistry_edges")
    op.drop_index("ix_chemistry_edges_team_id", table_name="chemistry_edges")
    op.drop_table("chemistry_edges")

    op.drop_index("ix_standings_snapshots_team_as_of", table_name="standings_snapshots")
    op.drop_index("ix_standings_snapshots_competition_as_of", table_name="standings_snapshots")
    op.drop_index("ix_standings_snapshots_as_of_date", table_name="standings_snapshots")
    op.drop_index("ix_standings_snapshots_team_id", table_name="standings_snapshots")
    op.drop_index("ix_standings_snapshots_season_id", table_name="standings_snapshots")
    op.drop_index("ix_standings_snapshots_competition_id", table_name="standings_snapshots")
    op.drop_table("standings_snapshots")

    op.drop_index("ix_team_match_stats_team_as_of", table_name="team_match_stats")
    op.drop_index("ix_team_match_stats_as_of_date", table_name="team_match_stats")
    op.drop_index("ix_team_match_stats_team_id", table_name="team_match_stats")
    op.drop_index("ix_team_match_stats_match_id", table_name="team_match_stats")
    op.drop_table("team_match_stats")

    op.drop_index("ix_player_ratings_player_type_as_of", table_name="player_ratings")
    op.drop_index("ix_player_ratings_as_of_date", table_name="player_ratings")
    op.drop_index("ix_player_ratings_team_id", table_name="player_ratings")
    op.drop_index("ix_player_ratings_player_id", table_name="player_ratings")
    op.drop_table("player_ratings")

    op.drop_index("ix_team_ratings_team_type_as_of", table_name="team_ratings")
    op.drop_index("ix_team_ratings_as_of_date", table_name="team_ratings")
    op.drop_index("ix_team_ratings_team_id", table_name="team_ratings")
    op.drop_table("team_ratings")

    op.drop_index("ix_tournament_groups_competition_order", table_name="tournament_groups")
    op.drop_index("ix_tournament_groups_stage_id", table_name="tournament_groups")
    op.drop_index("ix_tournament_groups_competition_id", table_name="tournament_groups")
    op.drop_table("tournament_groups")

    op.drop_index("ix_tournament_rounds_competition_order", table_name="tournament_rounds")
    op.drop_index("ix_tournament_rounds_stage_id", table_name="tournament_rounds")
    op.drop_index("ix_tournament_rounds_competition_id", table_name="tournament_rounds")
    op.drop_table("tournament_rounds")

    op.drop_index("ix_tournament_stages_competition_order", table_name="tournament_stages")
    op.drop_index("ix_tournament_stages_competition_id", table_name="tournament_stages")
    op.drop_table("tournament_stages")

    op.drop_column("match_predictions", "raw_p_away")
    op.drop_column("match_predictions", "raw_p_draw")
    op.drop_column("match_predictions", "raw_p_home")
