from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0005_stage5"
down_revision = "0004_stage4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "match_features",
        sa.Column("id", sa.String(length=220), nullable=False),
        sa.Column("match_prediction_id", sa.String(length=180), nullable=False),
        sa.Column("match_id", sa.String(length=128), nullable=False),
        sa.Column("feature_version", sa.String(length=128), nullable=False),
        sa.Column("chemistry_feature_version", sa.String(length=128), nullable=False),
        sa.Column("matchup_feature_version", sa.String(length=128), nullable=False),
        sa.Column("prediction_time_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lineup_chemistry_home", sa.Float(), nullable=False),
        sa.Column("lineup_chemistry_away", sa.Float(), nullable=False),
        sa.Column("lineup_chemistry_diff", sa.Float(), nullable=False),
        sa.Column("defensive_chemistry_diff", sa.Float(), nullable=False),
        sa.Column("midfield_chemistry_diff", sa.Float(), nullable=False),
        sa.Column("attacking_chemistry_diff", sa.Float(), nullable=False),
        sa.Column("left_side_chemistry_diff", sa.Float(), nullable=False),
        sa.Column("right_side_chemistry_diff", sa.Float(), nullable=False),
        sa.Column("central_spine_continuity_diff", sa.Float(), nullable=False),
        sa.Column("formation_stability_diff", sa.Float(), nullable=False),
        sa.Column("left_side_matchup", sa.Float(), nullable=False),
        sa.Column("right_side_matchup", sa.Float(), nullable=False),
        sa.Column("central_matchup", sa.Float(), nullable=False),
        sa.Column("aerial_matchup", sa.Float(), nullable=False),
        sa.Column("set_piece_matchup", sa.Float(), nullable=False),
        sa.Column("transition_matchup", sa.Float(), nullable=False),
        sa.Column("zone_matchup_diff", sa.Float(), nullable=False),
        sa.Column("style_matchup_diff", sa.Float(), nullable=False),
        sa.Column("chemistry_matchup_diff", sa.Float(), nullable=False),
        sa.Column("attack_vs_defense_value_diff", sa.Float(), nullable=False),
        sa.Column("midfield_control_diff", sa.Float(), nullable=False),
        sa.Column("gk_shot_stopping_diff", sa.Float(), nullable=False),
        sa.Column("features_jsonb", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"]),
        sa.ForeignKeyConstraint(["match_prediction_id"], ["match_predictions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("match_prediction_id", name="uq_match_features_prediction"),
    )
    op.create_index(op.f("ix_match_features_match_id"), "match_features", ["match_id"], unique=False)
    op.create_index(op.f("ix_match_features_match_prediction_id"), "match_features", ["match_prediction_id"], unique=False)
    op.create_index(
        "ix_match_features_match_prediction_time",
        "match_features",
        ["match_id", "prediction_time_utc"],
        unique=False,
    )
    op.create_index(
        "ix_match_features_versions",
        "match_features",
        ["feature_version", "chemistry_feature_version", "matchup_feature_version"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_match_features_versions", table_name="match_features")
    op.drop_index("ix_match_features_match_prediction_time", table_name="match_features")
    op.drop_index(op.f("ix_match_features_match_prediction_id"), table_name="match_features")
    op.drop_index(op.f("ix_match_features_match_id"), table_name="match_features")
    op.drop_table("match_features")
