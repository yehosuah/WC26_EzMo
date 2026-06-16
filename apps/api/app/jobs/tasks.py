from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any

from app.celery_app import celery_app
from app.db import SessionLocal
from app.bootstrap import bootstrap_model_data
from app.ingestion.source_refresh import refresh_stage7_sources
from app.ingestion.sync import run_source_sync
from app.ingestion.public_sources import (
    default_public_source_keys,
    optional_free_source_keys,
)
from app.ingestion.dynamic_ratings import build_dynamic_team_ratings
from app.jobs.feature_blender import evaluate_and_promote_feature_blender
from app.jobs.monitoring import run_model_monitoring_checks
from app.jobs.recalibrate import fit_rolling_calibrator
from app.jobs.score_predictions import score_completed_predictions
from app.jobs.tournament_state import refresh_live_tournament_state
from app.predictions.service import run_prediction_snapshots
from app.training.build_dataset import build_training_dataset_artifact
from app.training.evaluate_candidate import evaluate_candidate_model
from app.training.promote_candidate import promote_candidate_model, rollback_model_artifact
from app.training.train_candidate import train_candidate_model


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


@celery_app.task(name="wc26.refresh_worldcup_results")
def refresh_worldcup_results_task() -> dict[str, Any]:
    source_counts = refresh_stage7_sources("worldcup", force=True)
    result_sync = _sync_source("result_sync")
    with SessionLocal() as db:
        tournament_state = refresh_live_tournament_state(db)
        score_summary = score_completed_predictions(db)
        recalibration = fit_rolling_calibrator(db)
        prediction_run = run_prediction_snapshots(db)
    return {
        "status": "success",
        "source_counts": source_counts,
        "result_sync": result_sync,
        "competitions_processed": tournament_state.competitions_processed,
        "completed_matches_used": tournament_state.completed_matches_used,
        "standings_snapshots_written": tournament_state.standings_snapshots_written,
        "scored_predictions": score_summary.scored_predictions,
        "metric_rows": score_summary.metric_rows,
        "calibration_run_id": recalibration.calibration_run_id,
        "calibration_version": recalibration.calibration_version,
        "calibration_sample_count": recalibration.sample_count,
        "calibration_warning": recalibration.warning,
        "prediction_run_id": prediction_run.id,
        "matches_predicted": prediction_run.metadata_json.get("matches_predicted", 0),
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


@celery_app.task(name="wc26.refresh_all_sources")
def refresh_all_sources_task() -> dict[str, Any]:
    source_counts = refresh_stage7_sources("all", force=True)
    sync_results = [_sync_source(key) for key in registered_refresh_sync_keys()]
    with SessionLocal() as db:
        tournament_state = refresh_live_tournament_state(db)
        dynamic_ratings = build_dynamic_team_ratings(db, as_of=datetime.now(timezone.utc))
        summary = bootstrap_model_data(db, as_of=datetime.now(timezone.utc))
    return {
        "status": "success",
        "source_counts": source_counts,
        "sync_results": sync_results,
        "tournament_state": {
            "competitions_processed": tournament_state.competitions_processed,
            "completed_matches_used": tournament_state.completed_matches_used,
            "standings_snapshots_written": tournament_state.standings_snapshots_written,
        },
        "dynamic_ratings": {
            "matches_used": dynamic_ratings.matches_used,
            "rating_rows_written": dynamic_ratings.rating_rows_written,
        },
        "records_seen": summary.records_seen,
        "backtest_predictions": summary.backtest_predictions,
        "calibration_version": summary.calibration_version,
        "calibration_sample_count": summary.calibration_sample_count,
        "prediction_run_id": summary.prediction_run_id,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


def registered_refresh_sync_keys() -> list[str]:
    return [
        "fixture_sync",
        "result_sync",
        "lineup_sync",
        "player_value_sync",
        "elo_sync",
        *default_public_source_keys(),
        *optional_free_source_keys(),
    ]


def _sync_many(source_keys: list[str]) -> list[dict[str, Any]]:
    return [_sync_source(source_key) for source_key in source_keys]


@celery_app.task(name="wc26.sync_fixtures")
def sync_fixtures_task() -> dict[str, Any]:
    return _sync_source("fixture_sync")


@celery_app.task(name="wc26.sync_results")
def sync_results_task() -> dict[str, Any]:
    source_counts = refresh_stage7_sources("worldcup", force=True)
    result = _sync_source("result_sync")
    return {**result, "source_counts": source_counts}


@celery_app.task(name="wc26.sync_lineups")
def sync_lineups_task() -> dict[str, Any]:
    return _sync_source("lineup_sync")


@celery_app.task(name="wc26.sync_player_values")
def sync_player_values_task() -> dict[str, Any]:
    return _sync_source("player_value_sync")


@celery_app.task(name="wc26.sync_ratings")
def sync_ratings_task() -> dict[str, Any]:
    return _sync_source("elo_sync")


@celery_app.task(name="wc26.refresh_public_sources")
def refresh_public_sources_task() -> dict[str, Any]:
    results = _sync_many(default_public_source_keys())
    return {
        "status": "completed",
        "sync_results": results,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


@celery_app.task(name="wc26.refresh_optional_free_sources")
def refresh_optional_free_sources_task() -> dict[str, Any]:
    results = _sync_many(optional_free_source_keys())
    return {
        "status": "completed",
        "sync_results": results,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


@celery_app.task(name="wc26.normalize_source_lake")
def normalize_source_lake_task() -> dict[str, Any]:
    return {
        "status": "completed",
        "message": "Source lake payloads are normalized during each source sync.",
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


@celery_app.task(name="wc26.build_dynamic_ratings")
def build_dynamic_ratings_task() -> dict[str, Any]:
    with SessionLocal() as db:
        summary = build_dynamic_team_ratings(db)
    return {
        "status": "completed",
        "matches_used": summary.matches_used,
        "rating_rows_written": summary.rating_rows_written,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


@celery_app.task(name="wc26.build_training_dataset")
def build_training_dataset_task(limit: int | None = None) -> dict[str, Any]:
    with SessionLocal() as db:
        result = build_training_dataset_artifact(db, limit=limit)
    return {
        "status": result.status,
        "row_count": result.row_count,
        "output_path": result.output_path,
        "feature_version": result.feature_version,
    }


@celery_app.task(name="wc26.train_candidate_model")
def train_candidate_model_task(limit: int | None = None) -> dict[str, Any]:
    with SessionLocal() as db:
        result = train_candidate_model(db, limit=limit)
    return result.__dict__


@celery_app.task(name="wc26.evaluate_candidate_model")
def evaluate_candidate_model_task(candidate_version: str | None = None) -> dict[str, Any]:
    with SessionLocal() as db:
        result = evaluate_candidate_model(db, candidate_version=candidate_version)
    return result.__dict__


@celery_app.task(name="wc26.promote_model")
def promote_model_task(candidate_version: str | None = None) -> dict[str, Any]:
    with SessionLocal() as db:
        result = promote_candidate_model(db, candidate_version=candidate_version)
    return result.__dict__


@celery_app.task(name="wc26.train_evaluate_promote_model")
def train_evaluate_promote_model_task(limit: int | None = None) -> dict[str, Any]:
    with SessionLocal() as db:
        training_tournament_state = refresh_live_tournament_state(db)
        train_result = train_candidate_model(db, limit=limit)
        evaluation = evaluate_candidate_model(
            db,
            candidate_version=train_result.candidate_version,
        )
        promotion = None
        prediction_run = None
        prediction_tournament_state = None
        if evaluation.status == "completed":
            promotion = promote_candidate_model(
                db,
                candidate_version=train_result.candidate_version,
            )
            if promotion.status == "completed":
                prediction_tournament_state = refresh_live_tournament_state(db)
                prediction_run = run_prediction_snapshots(db)
        return {
            "status": (
                "completed"
                if promotion is not None and promotion.status == "completed"
                else "blocked"
            ),
            "candidate_version": train_result.candidate_version,
            "training": result_dict(train_result),
            "evaluation": result_dict(evaluation),
            "promotion": result_dict(promotion) if promotion is not None else None,
            "training_tournament_state": tournament_state_dict(training_tournament_state),
            "prediction_tournament_state": (
                tournament_state_dict(prediction_tournament_state)
                if prediction_tournament_state is not None
                else None
            ),
            "prediction_run_id": prediction_run.id if prediction_run is not None else None,
            "matches_predicted": (
                prediction_run.metadata_json.get("matches_predicted", 0)
                if prediction_run is not None
                else 0
            ),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }


def result_dict(result: object) -> dict[str, Any]:
    if is_dataclass(result):
        return asdict(result)
    preferred_keys = (
        "status",
        "candidate_version",
        "warning",
        "promoted_artifact_ids",
        "metric_count",
        "gate_results",
        "calibration_run_id",
        "sample_count",
        "model_key",
        "lightgbm_model_version",
        "calibration_artifact_version",
        "artifact_count",
    )
    return {
        key: getattr(result, key)
        for key in preferred_keys
        if hasattr(result, key)
    }


def tournament_state_dict(result: object) -> dict[str, int]:
    return {
        "competitions_processed": int(getattr(result, "competitions_processed", 0) or 0),
        "completed_matches_used": int(getattr(result, "completed_matches_used", 0) or 0),
        "standings_snapshots_written": int(
            getattr(result, "standings_snapshots_written", 0) or 0
        ),
    }


@celery_app.task(name="wc26.rollback_model")
def rollback_model_task(model_key: str = "blender_v2") -> dict[str, Any]:
    with SessionLocal() as db:
        result = rollback_model_artifact(db, model_key=model_key)
    return result.__dict__


@celery_app.task(name="wc26.run_predictions")
def run_predictions_task() -> dict[str, Any]:
    with SessionLocal() as db:
        tournament_state = refresh_live_tournament_state(db)
        run = run_prediction_snapshots(db)
        return {
            "status": run.status,
            "run_id": run.id,
            "model_version": run.model_version,
            "feature_version": run.feature_version,
            "calibration_version": run.calibration_version,
            "matches_predicted": run.metadata_json.get("matches_predicted", 0),
            "tournament_state": tournament_state_dict(tournament_state),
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


@celery_app.task(name="wc26.run_model_monitoring_checks")
def run_model_monitoring_checks_task() -> dict[str, Any]:
    with SessionLocal() as db:
        result = run_model_monitoring_checks(db)
    return {
        "status": result.status,
        "generated_at": result.generated_at.isoformat(),
        "metric_count": result.metric_count,
        "drift_alerts": result.drift_alerts,
        "warning_codes": result.warning_codes,
    }


@celery_app.task(name="wc26.recalibrate")
def recalibrate_task() -> dict[str, Any]:
    with SessionLocal() as db:
        tournament_state = refresh_live_tournament_state(db)
        result = fit_rolling_calibrator(db)
    return {
        "status": "completed",
        "calibration_run_id": result.calibration_run_id,
        "calibration_version": result.calibration_version,
        "is_trained": result.is_trained,
        "sample_count": result.sample_count,
        "calibration_sample_count": result.sample_count,
        "tournament_state": tournament_state_dict(tournament_state),
        "warning": result.warning,
    }


@celery_app.task(name="wc26.evaluate_feature_blender")
def evaluate_feature_blender_task() -> dict[str, Any]:
    with SessionLocal() as db:
        result = evaluate_and_promote_feature_blender(db)
    return {
        "status": "completed",
        "calibration_run_id": result.calibration_run_id,
        "calibration_version": result.calibration_version,
        "sample_count": result.sample_count,
        "evaluation_sample_count": result.evaluation_sample_count,
        "promoted_feature_groups": list(result.promoted_feature_groups),
        "warning": result.warning,
    }
