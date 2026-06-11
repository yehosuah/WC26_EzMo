from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.celery_app import celery_app
from app.db import SessionLocal
from app.bootstrap import bootstrap_model_data
from app.ingestion.sync import run_source_sync
from app.jobs.recalibrate import fit_rolling_calibrator
from app.jobs.score_predictions import score_completed_predictions
from app.predictions.service import run_prediction_snapshots


@celery_app.task(name="wc26.seed_worldcup")
def seed_worldcup_task() -> dict[str, Any]:
    as_of = datetime.now(timezone.utc)
    with SessionLocal() as db:
        summary = bootstrap_model_data(db, as_of=as_of)
        return {
            "status": "success",
            "source": "worldcup",
            "records_seen": summary.records_seen,
            "backtest_predictions": summary.backtest_predictions,
            "calibration_version": summary.calibration_version,
            "calibration_sample_count": summary.calibration_sample_count,
            "lineup_snapshots": summary.lineup_snapshots,
            "match_feature_snapshots": summary.match_feature_snapshots,
            "matches_with_lineup_valuation": summary.matches_with_lineup_valuation,
            "matches_with_chemistry_values": summary.matches_with_chemistry_values,
            "prediction_run_id": summary.prediction_run_id,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }


def _sync_source(source_key: str) -> dict[str, Any]:
    with SessionLocal() as db:
        run = run_source_sync(db, source_key)
        return {
            "status": run.status,
            "run_id": run.id,
            "source_key": run.source_key,
            "source_type": run.source_type,
            "records_seen": run.records_seen,
            "records_created": run.records_created,
            "records_updated": run.records_updated,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        }


@celery_app.task(name="wc26.sync_source")
def sync_source_task(source_key: str) -> dict[str, Any]:
    return _sync_source(source_key)


@celery_app.task(name="wc26.sync_fixtures")
def sync_fixtures_task() -> dict[str, Any]:
    return _sync_source("fixture_sync")


@celery_app.task(name="wc26.sync_results")
def sync_results_task() -> dict[str, Any]:
    return _sync_source("result_sync")


@celery_app.task(name="wc26.sync_lineups")
def sync_lineups_task() -> dict[str, Any]:
    return _sync_source("lineup_sync")


@celery_app.task(name="wc26.sync_player_values")
def sync_player_values_task() -> dict[str, Any]:
    return _sync_source("player_value_sync")


@celery_app.task(name="wc26.sync_ratings")
def sync_ratings_task() -> dict[str, Any]:
    return _sync_source("elo_sync")


@celery_app.task(name="wc26.run_predictions")
def run_predictions_task() -> dict[str, Any]:
    with SessionLocal() as db:
        run = run_prediction_snapshots(db)
        return {
            "status": run.status,
            "run_id": run.id,
            "model_version": run.model_version,
            "feature_version": run.feature_version,
            "calibration_version": run.calibration_version,
            "matches_predicted": run.metadata_json.get("matches_predicted", 0),
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        }


@celery_app.task(name="wc26.score_predictions")
def score_predictions_task() -> dict[str, Any]:
    with SessionLocal() as db:
        summary = score_completed_predictions(db)
    return {
        "status": "completed",
        "scored_predictions": summary.scored_predictions,
        "metric_rows": summary.metric_rows,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


@celery_app.task(name="wc26.recalibrate")
def recalibrate_task() -> dict[str, Any]:
    with SessionLocal() as db:
        result = fit_rolling_calibrator(db)
    return {
        "status": "completed",
        "calibration_run_id": result.calibration_run_id,
        "calibration_version": result.calibration_version,
        "is_trained": result.is_trained,
        "sample_count": result.sample_count,
        "warning": result.warning,
    }
