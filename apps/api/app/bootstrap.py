from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ingestion.worldcup import seed_worldcup_2026
from app.jobs.backfill import backfill_historical_scored_predictions
from app.jobs.recalibrate import fit_rolling_calibrator
from app.jobs.score_predictions import run_prediction_snapshots
from app.models import Competition, LineupFeatureSnapshot, Match, MatchFeatureSnapshot


@dataclass(frozen=True)
class BootstrapSummary:
    records_seen: int
    backtest_predictions: int
    calibration_version: str
    calibration_sample_count: int
    prediction_run_id: str
    worldcup_matches: int
    lineup_snapshots: int
    match_feature_snapshots: int
    matches_with_lineup_valuation: int
    matches_with_chemistry_values: int


def bootstrap_model_data(
    db: Session,
    *,
    as_of: datetime | None = None,
    min_samples: int = 500,
) -> BootstrapSummary:
    as_of = _ensure_utc(as_of or datetime.now(timezone.utc))
    seed_run = seed_worldcup_2026(db, training_cutoff=as_of)
    backfill = backfill_historical_scored_predictions(db, as_of=as_of)
    calibration = fit_rolling_calibrator(db, as_of=as_of, min_samples=min_samples)
    prediction_run = run_prediction_snapshots(
        db,
        predicted_at=as_of + timedelta(seconds=1),
    )
    summary = _visible_worldcup_surface_summary(
        db,
        records_seen=seed_run.records_seen,
        backtest_predictions=backfill.scored_predictions,
        calibration_version=calibration.calibration_version,
        calibration_sample_count=calibration.sample_count,
        prediction_run_id=prediction_run.id,
    )
    _assert_worldcup_surfaces_populated(summary)
    return summary


def _visible_worldcup_surface_summary(
    db: Session,
    *,
    records_seen: int,
    backtest_predictions: int,
    calibration_version: str,
    calibration_sample_count: int,
    prediction_run_id: str,
) -> BootstrapSummary:
    matches = db.scalars(
        select(Match)
        .join(Competition, Match.competition_id == Competition.id)
        .where(
            Competition.slug == "fifa_world_cup",
            Match.season.has(season_key="2026"),
            Match.status == "scheduled",
        )
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()
    match_ids = {match.id for match in matches}
    latest_lineups = _latest_lineup_snapshots(db, match_ids)
    latest_features = _latest_match_feature_snapshots(db, match_ids)
    matches_with_lineup_valuation = sum(
        1
        for match_id, snapshot in latest_lineups.items()
        if snapshot.expected_xi_value_home > 0 and snapshot.expected_xi_value_away > 0
    )
    matches_with_chemistry_values = sum(
        1
        for match_id, snapshot in latest_features.items()
        if _has_chemistry_values(snapshot)
    )
    return BootstrapSummary(
        records_seen=records_seen,
        backtest_predictions=backtest_predictions,
        calibration_version=calibration_version,
        calibration_sample_count=calibration_sample_count,
        prediction_run_id=prediction_run_id,
        worldcup_matches=len(matches),
        lineup_snapshots=len(latest_lineups),
        match_feature_snapshots=len(latest_features),
        matches_with_lineup_valuation=matches_with_lineup_valuation,
        matches_with_chemistry_values=matches_with_chemistry_values,
    )


def _latest_lineup_snapshots(
    db: Session,
    match_ids: set[str],
) -> dict[str, LineupFeatureSnapshot]:
    if not match_ids:
        return {}
    latest_ids = (
        select(
            LineupFeatureSnapshot.id.label("id"),
            func.row_number()
            .over(
                partition_by=LineupFeatureSnapshot.match_id,
                order_by=(
                    LineupFeatureSnapshot.prediction_time_utc.desc(),
                    LineupFeatureSnapshot.id.desc(),
                ),
            )
            .label("row_number"),
        )
        .where(LineupFeatureSnapshot.match_id.in_(match_ids))
        .subquery()
    )
    rows = db.scalars(
        select(LineupFeatureSnapshot)
        .join(latest_ids, LineupFeatureSnapshot.id == latest_ids.c.id)
        .where(latest_ids.c.row_number == 1)
    ).all()
    return {row.match_id: row for row in rows}


def _latest_match_feature_snapshots(
    db: Session,
    match_ids: set[str],
) -> dict[str, MatchFeatureSnapshot]:
    if not match_ids:
        return {}
    latest_ids = (
        select(
            MatchFeatureSnapshot.id.label("id"),
            func.row_number()
            .over(
                partition_by=MatchFeatureSnapshot.match_id,
                order_by=(
                    MatchFeatureSnapshot.prediction_time_utc.desc(),
                    MatchFeatureSnapshot.id.desc(),
                ),
            )
            .label("row_number"),
        )
        .where(MatchFeatureSnapshot.match_id.in_(match_ids))
        .subquery()
    )
    rows = db.scalars(
        select(MatchFeatureSnapshot)
        .join(latest_ids, MatchFeatureSnapshot.id == latest_ids.c.id)
        .where(latest_ids.c.row_number == 1)
    ).all()
    return {row.match_id: row for row in rows}


def _has_chemistry_values(snapshot: MatchFeatureSnapshot) -> bool:
    chemistry = snapshot.features_jsonb.get("chemistry", {})
    if not isinstance(chemistry, dict):
        return False
    features = chemistry.get("features", {})
    home = chemistry.get("home", {})
    away = chemistry.get("away", {})
    if not isinstance(features, dict) or not isinstance(home, dict) or not isinstance(away, dict):
        return False
    return (
        "lineup_chemistry_home" in features
        and "lineup_chemistry_away" in features
        and float(features["lineup_chemistry_home"]) > 0
        and float(features["lineup_chemistry_away"]) > 0
        and bool(home.get("pair_links"))
        and bool(away.get("pair_links"))
    )


def _assert_worldcup_surfaces_populated(summary: BootstrapSummary) -> None:
    if summary.worldcup_matches == 0:
        raise RuntimeError("World Cup bootstrap did not load scheduled 2026 matches.")
    if summary.lineup_snapshots < summary.worldcup_matches:
        raise RuntimeError(
            "World Cup bootstrap did not create lineup snapshots for every scheduled match."
        )
    if summary.match_feature_snapshots < summary.worldcup_matches:
        raise RuntimeError(
            "World Cup bootstrap did not create chemistry/matchup snapshots for every scheduled match."
        )
    if summary.matches_with_lineup_valuation < summary.worldcup_matches:
        raise RuntimeError(
            "World Cup bootstrap created snapshots, but some visible matches still have zero XI valuation."
        )
    if summary.matches_with_chemistry_values < summary.worldcup_matches:
        raise RuntimeError(
            "World Cup bootstrap created snapshots, but some visible matches still have missing chemistry values."
        )


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def main() -> None:
    from app.db import SessionLocal

    with SessionLocal() as db:
        summary = bootstrap_model_data(db)
    print(
        "Bootstrapped WC26 model data "
        f"({summary.records_seen} records, "
        f"{summary.backtest_predictions} backtest predictions, "
        f"{summary.lineup_snapshots}/{summary.worldcup_matches} lineup valuations, "
        f"{summary.match_feature_snapshots}/{summary.worldcup_matches} chemistry snapshots, "
        f"calibration={summary.calibration_version}, "
        f"prediction_run={summary.prediction_run_id})."
    )


if __name__ == "__main__":
    main()
