from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Competition(Base):
    __tablename__ = "competitions"

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    slug: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    country_code: Mapped[Optional[str]] = mapped_column(String(3))
    competition_type: Mapped[str] = mapped_column(String(64), nullable=False)
    team_type: Mapped[str] = mapped_column(String(64), nullable=False)
    has_neutral_sites: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    seasons: Mapped[List["Season"]] = relationship(back_populates="competition")
    matches: Mapped[List["Match"]] = relationship(back_populates="competition")


class Season(Base):
    __tablename__ = "seasons"
    __table_args__ = (
        UniqueConstraint("competition_id", "season_key", name="uq_seasons_competition_key"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id"), nullable=False)
    season_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date)

    competition: Mapped[Competition] = relationship(back_populates="seasons")
    matches: Mapped[List["Match"]] = relationship(back_populates="season")


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (
        UniqueConstraint("slug", "country_code", "team_type", name="uq_teams_slug_country_type"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    slug: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    canonical_name: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    country_code: Mapped[Optional[str]] = mapped_column(String(3))
    team_type: Mapped[str] = mapped_column(String(64), nullable=False)


class Player(Base):
    __tablename__ = "players"
    __table_args__ = (
        UniqueConstraint("slug", "country_code", name="uq_players_slug_country"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    slug: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    canonical_name: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    birth_date: Mapped[Optional[date]] = mapped_column(Date)
    primary_position: Mapped[Optional[str]] = mapped_column(String(32))
    position_group: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    country_code: Mapped[Optional[str]] = mapped_column(String(3))


class TeamMembership(Base):
    __tablename__ = "team_memberships"
    __table_args__ = (
        Index("ix_team_memberships_team_as_of", "team_id", "as_of_date"),
        Index("ix_team_memberships_player_as_of", "player_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(180), primary_key=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"), index=True, nullable=False)
    valid_from: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    squad_status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    shirt_number: Mapped[Optional[int]] = mapped_column(Integer)

    team: Mapped[Team] = relationship()
    player: Mapped[Player] = relationship()


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("source", "source_match_id", name="uq_matches_source_match"),
        Index("ix_matches_kickoff_at", "kickoff_at"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    source_match_id: Mapped[str] = mapped_column(String(128), nullable=False)
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id"), nullable=False)
    season_id: Mapped[str] = mapped_column(ForeignKey("seasons.id"), nullable=False)
    home_team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), nullable=False)
    away_team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), nullable=False)
    kickoff_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    stage: Mapped[Optional[str]] = mapped_column(String(128))
    round: Mapped[Optional[str]] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    home_score_ft: Mapped[Optional[int]] = mapped_column(Integer)
    away_score_ft: Mapped[Optional[int]] = mapped_column(Integer)
    target_wdl: Mapped[Optional[str]] = mapped_column(String(1))
    is_neutral_site: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    venue_type: Mapped[str] = mapped_column(String(32), default="home_away", nullable=False)
    venue_name: Mapped[Optional[str]] = mapped_column(String(255))
    venue_city: Mapped[Optional[str]] = mapped_column(String(128))
    venue_country_code: Mapped[Optional[str]] = mapped_column(String(3))

    competition: Mapped[Competition] = relationship(back_populates="matches")
    season: Mapped[Season] = relationship(back_populates="matches")
    home_team: Mapped[Team] = relationship(foreign_keys=[home_team_id])
    away_team: Mapped[Team] = relationship(foreign_keys=[away_team_id])
    predictions: Mapped[List["MatchPrediction"]] = relationship(back_populates="match")


class PlayerValue(Base):
    __tablename__ = "player_values"
    __table_args__ = (
        Index("ix_player_values_player_as_of", "player_id", "as_of_date"),
        Index("ix_player_values_team_as_of", "team_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(180), primary_key=True)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"), index=True, nullable=False)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    market_value: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[Optional[str]] = mapped_column(String(3))
    source: Mapped[str] = mapped_column(String(64), nullable=False)

    player: Mapped[Player] = relationship()
    team: Mapped[Team] = relationship()


class PlayerMatchStat(Base):
    __tablename__ = "player_match_stats"
    __table_args__ = (
        UniqueConstraint("match_id", "team_id", "player_id", name="uq_player_match_stats_player"),
        Index("ix_player_match_stats_team_as_of", "team_id", "as_of_date"),
        Index("ix_player_match_stats_player_as_of", "player_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"), index=True, nullable=False)
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    position: Mapped[Optional[str]] = mapped_column(String(32))
    position_group: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    is_starter: Mapped[bool] = mapped_column(Boolean, nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    match: Mapped[Match] = relationship()
    team: Mapped[Team] = relationship()
    player: Mapped[Player] = relationship()


class Lineup(Base):
    __tablename__ = "lineups"
    __table_args__ = (
        Index("ix_lineups_match_team_as_of", "match_id", "team_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(180), primary_key=True)
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    formation: Mapped[Optional[str]] = mapped_column(String(32))
    as_of_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)

    match: Mapped[Match] = relationship()
    team: Mapped[Team] = relationship()
    players: Mapped[List["LineupPlayer"]] = relationship(
        back_populates="lineup",
        cascade="all, delete-orphan",
    )


class LineupPlayer(Base):
    __tablename__ = "lineup_players"
    __table_args__ = (
        Index("ix_lineup_players_lineup_starter", "lineup_id", "is_starter"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    lineup_id: Mapped[str] = mapped_column(ForeignKey("lineups.id"), index=True, nullable=False)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"), index=True, nullable=False)
    is_starter: Mapped[bool] = mapped_column(Boolean, nullable=False)
    position: Mapped[Optional[str]] = mapped_column(String(32))
    position_group: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    minutes: Mapped[Optional[int]] = mapped_column(Integer)

    lineup: Mapped[Lineup] = relationship(back_populates="players")
    team: Mapped[Team] = relationship()
    player: Mapped[Player] = relationship()


class PlayerAvailabilitySnapshot(Base):
    __tablename__ = "player_availability_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "match_id",
            "team_id",
            "player_id",
            "source",
            "source_record_id",
            "as_of",
            name="uq_player_availability_snapshot_identity",
        ),
        Index(
            "ix_player_availability_snapshots_match_as_of",
            "match_id",
            "as_of",
        ),
        Index(
            "ix_player_availability_snapshots_player_as_of",
            "player_id",
            "as_of",
        ),
        Index(
            "ix_player_availability_snapshots_team_as_of",
            "team_id",
            "as_of",
        ),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"), index=True, nullable=False)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    match_id: Mapped[Optional[str]] = mapped_column(ForeignKey("matches.id"), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    severity: Mapped[Optional[str]] = mapped_column(String(32))
    expected_return_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    source_record_id: Mapped[Optional[str]] = mapped_column(String(160), index=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    match: Mapped[Optional[Match]] = relationship()
    team: Mapped[Team] = relationship()
    player: Mapped[Player] = relationship()


class SourceEntityMapping(Base):
    __tablename__ = "source_entity_mappings"
    __table_args__ = (
        UniqueConstraint("source", "entity_type", "source_key", name="uq_source_mapping_key"),
        Index("ix_source_mapping_canonical", "entity_type", "canonical_id"),
    )

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_key: Mapped[str] = mapped_column(String(255), nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_id: Mapped[str] = mapped_column(String(128), nullable=False)


class PredictionRun(Base):
    __tablename__ = "prediction_runs"

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    model_version: Mapped[str] = mapped_column(String(96), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(128), nullable=False)
    calibration_version: Mapped[str] = mapped_column(String(128), nullable=False)
    run_kind: Mapped[str] = mapped_column(String(32), default="live", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    predictions: Mapped[List["MatchPrediction"]] = relationship(back_populates="prediction_run")


class MatchPrediction(Base):
    __tablename__ = "match_predictions"
    __table_args__ = (
        Index("ix_match_predictions_match_predicted", "match_id", "predicted_at"),
        Index(
            "uq_match_predictions_current_match_type",
            "match_id",
            "prediction_type",
            unique=True,
            postgresql_where=text(
                "status = 'current' AND prediction_type <> 'historical_backtest'"
            ),
        ).ddl_if(dialect="postgresql"),
    )

    id: Mapped[str] = mapped_column(String(180), primary_key=True)
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    prediction_run_id: Mapped[str] = mapped_column(
        ForeignKey("prediction_runs.id"), index=True, nullable=False
    )
    model_version: Mapped[str] = mapped_column(String(96), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(128), nullable=False)
    calibration_version: Mapped[str] = mapped_column(String(128), nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    prediction_type: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_p_home: Mapped[float] = mapped_column(Float, nullable=False)
    raw_p_draw: Mapped[float] = mapped_column(Float, nullable=False)
    raw_p_away: Mapped[float] = mapped_column(Float, nullable=False)
    p_home: Mapped[float] = mapped_column(Float, nullable=False)
    p_draw: Mapped[float] = mapped_column(Float, nullable=False)
    p_away: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_class: Mapped[str] = mapped_column(String(1), nullable=False)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False)
    entropy: Mapped[float] = mapped_column(Float, nullable=False)
    is_calibrated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    result_wdl: Mapped[Optional[str]] = mapped_column(String(1))
    log_loss: Mapped[Optional[float]] = mapped_column(Float)
    brier_score: Mapped[Optional[float]] = mapped_column(Float)
    ranked_probability_score: Mapped[Optional[float]] = mapped_column(Float)

    match: Mapped[Match] = relationship(back_populates="predictions")
    prediction_run: Mapped[PredictionRun] = relationship(back_populates="predictions")
    components: Mapped[List["PredictionComponent"]] = relationship(
        back_populates="match_prediction",
        cascade="all, delete-orphan",
    )
    lineup_snapshot: Mapped[Optional["LineupFeatureSnapshot"]] = relationship(
        back_populates="match_prediction",
        cascade="all, delete-orphan",
        uselist=False,
    )
    match_feature_snapshot: Mapped[Optional["MatchFeatureSnapshot"]] = relationship(
        back_populates="match_prediction",
        cascade="all, delete-orphan",
        uselist=False,
    )


class PredictionComponent(Base):
    __tablename__ = "prediction_components"
    __table_args__ = (
        Index("ix_prediction_components_prediction", "match_prediction_id"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    match_prediction_id: Mapped[str] = mapped_column(
        ForeignKey("match_predictions.id"), nullable=False
    )
    component_name: Mapped[str] = mapped_column(String(96), nullable=False)
    p_home: Mapped[float] = mapped_column(Float, nullable=False)
    p_draw: Mapped[float] = mapped_column(Float, nullable=False)
    p_away: Mapped[float] = mapped_column(Float, nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    impact_home: Mapped[float] = mapped_column(Float, nullable=False)
    impact_draw: Mapped[float] = mapped_column(Float, nullable=False)
    impact_away: Mapped[float] = mapped_column(Float, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    match_prediction: Mapped[MatchPrediction] = relationship(back_populates="components")


class LineupFeatureSnapshot(Base):
    __tablename__ = "lineup_feature_snapshots"
    __table_args__ = (
        UniqueConstraint("match_prediction_id", name="uq_lineup_feature_snapshot_prediction"),
        Index("ix_lineup_feature_snapshots_match_prediction_time", "match_id", "prediction_time_utc"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    match_prediction_id: Mapped[str] = mapped_column(
        ForeignKey("match_predictions.id"), index=True, nullable=False
    )
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    prediction_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    home_status: Mapped[str] = mapped_column(String(32), nullable=False)
    away_status: Mapped[str] = mapped_column(String(32), nullable=False)
    home_formation: Mapped[Optional[str]] = mapped_column(String(32))
    away_formation: Mapped[Optional[str]] = mapped_column(String(32))
    expected_xi_value_home: Mapped[float] = mapped_column(Float, nullable=False)
    expected_xi_value_away: Mapped[float] = mapped_column(Float, nullable=False)
    xi_value_diff: Mapped[float] = mapped_column(Float, nullable=False)
    attack_value_vs_defense_diff: Mapped[float] = mapped_column(Float, nullable=False)
    midfield_value_diff: Mapped[float] = mapped_column(Float, nullable=False)
    gk_value_diff: Mapped[float] = mapped_column(Float, nullable=False)
    expected_missing_value_home: Mapped[float] = mapped_column(Float, nullable=False)
    expected_missing_value_away: Mapped[float] = mapped_column(Float, nullable=False)
    lineup_certainty_home: Mapped[float] = mapped_column(Float, nullable=False)
    lineup_certainty_away: Mapped[float] = mapped_column(Float, nullable=False)
    lineup_certainty_diff: Mapped[float] = mapped_column(Float, nullable=False)
    features_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    match_prediction: Mapped[MatchPrediction] = relationship(back_populates="lineup_snapshot")
    match: Mapped[Match] = relationship()


class MatchFeatureSnapshot(Base):
    __tablename__ = "match_features"
    __table_args__ = (
        UniqueConstraint("match_prediction_id", name="uq_match_features_prediction"),
        Index("ix_match_features_match_prediction_time", "match_id", "prediction_time_utc"),
        Index("ix_match_features_versions", "feature_version", "chemistry_feature_version", "matchup_feature_version"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    match_prediction_id: Mapped[str] = mapped_column(
        ForeignKey("match_predictions.id"), index=True, nullable=False
    )
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    feature_version: Mapped[str] = mapped_column(String(128), nullable=False)
    chemistry_feature_version: Mapped[str] = mapped_column(String(128), nullable=False)
    matchup_feature_version: Mapped[str] = mapped_column(String(128), nullable=False)
    prediction_time_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lineup_chemistry_home: Mapped[float] = mapped_column(Float, nullable=False)
    lineup_chemistry_away: Mapped[float] = mapped_column(Float, nullable=False)
    lineup_chemistry_diff: Mapped[float] = mapped_column(Float, nullable=False)
    defensive_chemistry_diff: Mapped[float] = mapped_column(Float, nullable=False)
    midfield_chemistry_diff: Mapped[float] = mapped_column(Float, nullable=False)
    attacking_chemistry_diff: Mapped[float] = mapped_column(Float, nullable=False)
    left_side_chemistry_diff: Mapped[float] = mapped_column(Float, nullable=False)
    right_side_chemistry_diff: Mapped[float] = mapped_column(Float, nullable=False)
    central_spine_continuity_diff: Mapped[float] = mapped_column(Float, nullable=False)
    formation_stability_diff: Mapped[float] = mapped_column(Float, nullable=False)
    left_side_matchup: Mapped[float] = mapped_column(Float, nullable=False)
    right_side_matchup: Mapped[float] = mapped_column(Float, nullable=False)
    central_matchup: Mapped[float] = mapped_column(Float, nullable=False)
    aerial_matchup: Mapped[float] = mapped_column(Float, nullable=False)
    set_piece_matchup: Mapped[float] = mapped_column(Float, nullable=False)
    transition_matchup: Mapped[float] = mapped_column(Float, nullable=False)
    zone_matchup_diff: Mapped[float] = mapped_column(Float, nullable=False)
    style_matchup_diff: Mapped[float] = mapped_column(Float, nullable=False)
    chemistry_matchup_diff: Mapped[float] = mapped_column(Float, nullable=False)
    attack_vs_defense_value_diff: Mapped[float] = mapped_column(Float, nullable=False)
    midfield_control_diff: Mapped[float] = mapped_column(Float, nullable=False)
    gk_shot_stopping_diff: Mapped[float] = mapped_column(Float, nullable=False)
    features_jsonb: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    match_prediction: Mapped[MatchPrediction] = relationship(back_populates="match_feature_snapshot")
    match: Mapped[Match] = relationship()


class CalibrationRun(Base):
    __tablename__ = "calibration_runs"

    id: Mapped[str] = mapped_column(String(180), primary_key=True)
    calibration_version: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    window_size: Mapped[int] = mapped_column(Integer, nullable=False)
    min_samples: Mapped[int] = mapped_column(Integer, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    warning: Mapped[Optional[str]] = mapped_column(String(128))
    parameters_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class ModelMetric(Base):
    __tablename__ = "model_metrics"
    __table_args__ = (
        Index("ix_model_metrics_model_window", "model_key", "window_start", "window_end"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    model_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    model_version: Mapped[str] = mapped_column(String(96), nullable=False)
    calibration_version: Mapped[str] = mapped_column(String(128), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    metric_value: Mapped[float] = mapped_column(Float, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dimensions_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class ModelAlert(Base):
    __tablename__ = "model_alerts"

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    alert_type: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    model_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    metric_name: Mapped[Optional[str]] = mapped_column(String(96))
    metric_value: Mapped[Optional[float]] = mapped_column(Float)
    threshold: Mapped[Optional[float]] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class TournamentStage(Base):
    __tablename__ = "tournament_stages"
    __table_args__ = (
        UniqueConstraint("competition_id", "name", name="uq_tournament_stages_competition_name"),
        Index("ix_tournament_stages_competition_order", "competition_id", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(160), primary_key=True)
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    stage_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    competition: Mapped[Competition] = relationship()


class TournamentRound(Base):
    __tablename__ = "tournament_rounds"
    __table_args__ = (
        UniqueConstraint("competition_id", "stage_id", "name", name="uq_tournament_rounds_scope_name"),
        Index("ix_tournament_rounds_competition_order", "competition_id", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(180), primary_key=True)
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id"), index=True, nullable=False)
    stage_id: Mapped[Optional[str]] = mapped_column(ForeignKey("tournament_stages.id"), index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    starts_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    competition: Mapped[Competition] = relationship()
    stage: Mapped[Optional[TournamentStage]] = relationship()


class TournamentGroup(Base):
    __tablename__ = "tournament_groups"
    __table_args__ = (
        UniqueConstraint("competition_id", "stage_id", "name", name="uq_tournament_groups_scope_name"),
        Index("ix_tournament_groups_competition_order", "competition_id", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(180), primary_key=True)
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id"), index=True, nullable=False)
    stage_id: Mapped[Optional[str]] = mapped_column(ForeignKey("tournament_stages.id"), index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    competition: Mapped[Competition] = relationship()
    stage: Mapped[Optional[TournamentStage]] = relationship()


class TeamRating(Base):
    __tablename__ = "team_ratings"
    __table_args__ = (
        Index("ix_team_ratings_team_type_as_of", "team_id", "rating_type", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    rating_type: Mapped[str] = mapped_column(String(64), nullable=False)
    rating_value: Mapped[float] = mapped_column(Float, nullable=False)
    uncertainty: Mapped[Optional[float]] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[Optional[str]] = mapped_column(String(96))
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    team: Mapped[Team] = relationship()


class PlayerRating(Base):
    __tablename__ = "player_ratings"
    __table_args__ = (
        Index("ix_player_ratings_player_type_as_of", "player_id", "rating_type", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"), index=True, nullable=False)
    team_id: Mapped[Optional[str]] = mapped_column(ForeignKey("teams.id"), index=True)
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    rating_type: Mapped[str] = mapped_column(String(64), nullable=False)
    rating_value: Mapped[float] = mapped_column(Float, nullable=False)
    uncertainty: Mapped[Optional[float]] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[Optional[str]] = mapped_column(String(96))
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    player: Mapped[Player] = relationship()
    team: Mapped[Optional[Team]] = relationship()


class TeamMatchStat(Base):
    __tablename__ = "team_match_stats"
    __table_args__ = (
        UniqueConstraint("match_id", "team_id", "source", name="uq_team_match_stats_source"),
        Index("ix_team_match_stats_team_as_of", "team_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    shots: Mapped[Optional[float]] = mapped_column(Float)
    shots_on_target: Mapped[Optional[float]] = mapped_column(Float)
    xg: Mapped[Optional[float]] = mapped_column(Float)
    possession: Mapped[Optional[float]] = mapped_column(Float)
    crosses: Mapped[Optional[float]] = mapped_column(Float)
    long_balls: Mapped[Optional[float]] = mapped_column(Float)
    set_piece_xg: Mapped[Optional[float]] = mapped_column(Float)
    pressing_proxy: Mapped[Optional[float]] = mapped_column(Float)
    fouls: Mapped[Optional[float]] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    match: Mapped[Match] = relationship()
    team: Mapped[Team] = relationship()


class StandingSnapshot(Base):
    __tablename__ = "standings_snapshots"
    __table_args__ = (
        Index("ix_standings_snapshots_competition_as_of", "competition_id", "as_of_date"),
        Index("ix_standings_snapshots_team_as_of", "team_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    competition_id: Mapped[str] = mapped_column(ForeignKey("competitions.id"), index=True, nullable=False)
    season_id: Mapped[Optional[str]] = mapped_column(ForeignKey("seasons.id"), index=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    stage: Mapped[Optional[str]] = mapped_column(String(128))
    round: Mapped[Optional[str]] = mapped_column(String(128))
    played: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    won: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    drawn: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lost: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    goals_for: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    goals_against: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    competition: Mapped[Competition] = relationship()
    season: Mapped[Optional[Season]] = relationship()
    team: Mapped[Team] = relationship()


class ChemistryEdge(Base):
    __tablename__ = "chemistry_edges"
    __table_args__ = (
        Index("ix_chemistry_edges_team_as_of", "team_id", "as_of_date"),
        Index("ix_chemistry_edges_players", "player_a_id", "player_b_id"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    team_id: Mapped[str] = mapped_column(ForeignKey("teams.id"), index=True, nullable=False)
    player_a_id: Mapped[str] = mapped_column(ForeignKey("players.id"), index=True, nullable=False)
    player_b_id: Mapped[str] = mapped_column(ForeignKey("players.id"), index=True, nullable=False)
    edge_type: Mapped[str] = mapped_column(String(32), nullable=False)
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    minutes_together: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    co_starts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    shared_matches: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    certainty: Mapped[float] = mapped_column(Float, nullable=False)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    team: Mapped[Team] = relationship()
    player_a: Mapped[Player] = relationship(foreign_keys=[player_a_id])
    player_b: Mapped[Player] = relationship(foreign_keys=[player_b_id])


class ExternalConsensusSnapshot(Base):
    __tablename__ = "external_consensus_snapshots"
    __table_args__ = (
        Index("ix_external_consensus_match_as_of", "match_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    match_id: Mapped[str] = mapped_column(ForeignKey("matches.id"), index=True, nullable=False)
    as_of_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    p_home: Mapped[float] = mapped_column(Float, nullable=False)
    p_draw: Mapped[float] = mapped_column(Float, nullable=False)
    p_away: Mapped[float] = mapped_column(Float, nullable=False)
    consensus_entropy: Mapped[Optional[float]] = mapped_column(Float)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)

    match: Mapped[Match] = relationship()


class SourceSyncRun(Base):
    __tablename__ = "source_sync_runs"
    __table_args__ = (
        Index("ix_source_sync_runs_source_started", "source_key", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    source_key: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    records_seen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_created: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    records_updated: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class JobRun(Base):
    __tablename__ = "job_runs"
    __table_args__ = (
        Index("ix_job_runs_task_enqueued", "task_name", "enqueued_at"),
        Index("ix_job_runs_action_enqueued", "action_key", "enqueued_at"),
        Index("ix_job_runs_status_completed", "status", "completed_at"),
    )

    task_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    task_name: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    action_key: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    label: Mapped[str] = mapped_column(String(96), nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    enqueued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), index=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    args_json: Mapped[list[object]] = mapped_column(JSON, default=list, nullable=False)
    kwargs_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    result_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    triggered_by: Mapped[str] = mapped_column(String(64), default="celery", nullable=False)


class DataQualityIssue(Base):
    __tablename__ = "data_quality_issues"
    __table_args__ = (
        Index("ix_data_quality_issues_status_severity", "status", "severity"),
        Index("ix_data_quality_issues_entity", "entity_type", "entity_id"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    issue_type: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(96), index=True, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[Optional[str]] = mapped_column(String(64))
    entity_id: Mapped[Optional[str]] = mapped_column(String(160))
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    details_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)


class ModelArtifact(Base):
    __tablename__ = "model_artifacts"
    __table_args__ = (
        Index("ix_model_artifacts_key_version", "model_key", "model_version"),
        Index("ix_model_artifacts_key_status", "model_key", "status"),
    )

    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    model_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    model_version: Mapped[str] = mapped_column(String(96), nullable=False)
    artifact_type: Mapped[str] = mapped_column(String(64), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="candidate", index=True, nullable=False)
    checksum: Mapped[Optional[str]] = mapped_column(String(128))
    feature_version: Mapped[Optional[str]] = mapped_column(String(128))
    package_version: Mapped[Optional[str]] = mapped_column(String(96))
    class_order_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    required_columns_json: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    promoted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    superseded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    parent_artifact_id: Mapped[Optional[str]] = mapped_column(String(220))
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSON, default=dict, nullable=False)
