from __future__ import annotations

import json
from datetime import datetime, timezone
from math import isfinite, log
from pathlib import Path
from typing import Iterable

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    Competition,
    LineupFeatureSnapshot,
    Match,
    MatchFeatureSnapshot,
    MatchPrediction,
    ModelArtifact,
    ModelMetric,
    PredictionRun,
)
from app.predictions.service import (
    ELO_WEIGHT,
    POISSON_WEIGHT,
    latest_eligible_calibration_run,
)
from app.schemas import (
    CalibrationBucketView,
    ConfidenceBucketView,
    CompetitionRef,
    MetricComparisonRow,
    ModelArtifactRow,
    ModelArtifactsResponse,
    ModelCalibrationResponse,
    ModelCalibrationMismatch,
    ModelCommandCenterResponse,
    ModelDisagreementRow,
    ModelDisagreementsResponse,
    ModelDriftMetric,
    ModelDriftResponse,
    ModelFeatureImportanceResponse,
    ModelFeatureImportanceRow,
    ModelPerformanceResponse,
    ModelPerformanceSummary,
    ModelPredictionDistribution,
    ModelPredictionCoverage,
    ModelRunDetailResponse,
    ModelRunPredictionRow,
    ModelRunRow,
    ModelRunsResponse,
    ModelStaleInputRow,
    ModelWarning,
    PredictionCall,
    ProbabilityTripletView,
    RollingMetricRow,
)
from wc26.evaluation.metrics import (
    CalibrationRecord,
    ProbabilityTriplet,
    classwise_calibration_buckets,
    confidence_bucket_summary,
    draw_calibration_error,
)

router = APIRouter(tags=["model"])

MODEL_LABELS = {
    "active_model": "Active model",
    "fixed_elo_poisson": "Fixed Elo/Poisson",
    "elo_only": "Elo-only baseline",
    "poisson_only": "Poisson-only baseline",
    "poisson_dixon_coles_only": "Poisson/Dixon-Coles-only baseline",
    "feature_blender_v1": "Feature blender v1",
    "lightgbm_multiclass": "LightGBM multiclass",
    "blender_v2": "Blender v2",
}

PROBABILITY_CLASS_LABELS = {
    "H": "home",
    "D": "draw",
    "A": "away",
}

MAX_DASHBOARD_SCORING_ROWS = 5000
MAX_DRIFT_ROWS = 1000


@router.get("/model/summary", response_model=ModelCommandCenterResponse)
def get_model_summary(db: Session = Depends(get_db)) -> ModelCommandCenterResponse:
    generated_at = datetime.now(timezone.utc)
    competition = world_cup_2026_competition(db)
    latest_run = latest_prediction_run(db)
    if competition is None:
        return ModelCommandCenterResponse(
            generated_at=generated_at,
            tournament=None,
            latest_run=model_run_row(latest_run) if latest_run is not None else None,
            prediction_coverage=ModelPredictionCoverage(
                total_scheduled=0,
                predicted_scheduled=0,
                missing_scheduled=0,
                coverage_rate=0.0,
            ),
            prediction_distribution=ModelPredictionDistribution(
                scheduled_prediction_count=0,
                average_top_probability=None,
                confidence_counts={"low": 0, "medium": 0, "high": 0},
                duplicate_current_prediction_count=0,
            ),
            calibration_mismatch=calibration_mismatch(latest_run, db),
            disagreements=[],
            stale_inputs=[],
            warnings=[
                ModelWarning(
                    severity="critical",
                    code="world_cup_2026_tournament_missing",
                    message="No World Cup 2026 tournament fixtures are available for prediction operations.",
                )
            ],
        )

    scheduled_matches = current_world_cup_slate(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, scheduled_matches)
    stale_inputs = stale_input_rows(
        db,
        scheduled_matches=scheduled_matches,
        latest_predictions=latest_predictions,
        latest_run=latest_run,
    )
    mismatch = calibration_mismatch(latest_run, db)
    coverage = prediction_coverage(scheduled_matches, latest_predictions)
    distribution = prediction_distribution(scheduled_matches, latest_predictions, db)
    warnings = summary_warnings(coverage, mismatch, stale_inputs)
    return ModelCommandCenterResponse(
        generated_at=generated_at,
        tournament=competition_ref(competition),
        latest_run=model_run_row(latest_run) if latest_run is not None else None,
        prediction_coverage=coverage,
        prediction_distribution=distribution,
        calibration_mismatch=mismatch,
        disagreements=current_slate_disagreements(list(latest_predictions.values()), limit=8),
        stale_inputs=stale_inputs[:12],
        warnings=warnings,
    )


@router.get("/model/runs", response_model=ModelRunsResponse)
def get_model_runs(db: Session = Depends(get_db)) -> ModelRunsResponse:
    runs = db.scalars(
        select(PredictionRun).order_by(PredictionRun.started_at.desc(), PredictionRun.id.asc())
    ).all()
    return ModelRunsResponse(
        generated_at=datetime.now(timezone.utc),
        runs=[model_run_row(run) for run in runs],
    )


@router.get("/model/artifacts", response_model=ModelArtifactsResponse)
def get_model_artifacts(db: Session = Depends(get_db)) -> ModelArtifactsResponse:
    artifacts = db.scalars(
        select(ModelArtifact).order_by(
            ModelArtifact.created_at.desc(),
            ModelArtifact.model_key.asc(),
            ModelArtifact.id.asc(),
        )
    ).all()
    return ModelArtifactsResponse(
        generated_at=datetime.now(timezone.utc),
        artifacts=[
            ModelArtifactRow(
                artifact_id=artifact.id,
                model_key=artifact.model_key,
                model_version=artifact.model_version,
                artifact_type=artifact.artifact_type,
                status=artifact.status,
                checksum=artifact.checksum,
                feature_version=artifact.feature_version,
                package_version=artifact.package_version,
                class_order=artifact.class_order_json,
                required_columns=artifact.required_columns_json,
                created_at=artifact.created_at,
                promoted_at=artifact.promoted_at,
                superseded_at=artifact.superseded_at,
                metadata=artifact.metadata_json,
            )
            for artifact in artifacts
        ],
    )


@router.get("/model/runs/{run_id}", response_model=ModelRunDetailResponse)
def get_model_run(run_id: str, db: Session = Depends(get_db)) -> ModelRunDetailResponse:
    run = db.get(PredictionRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Model run not found")
    predictions = db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.prediction_run_id == run.id)
        .order_by(MatchPrediction.predicted_at.asc(), MatchPrediction.id.asc())
    ).all()
    return ModelRunDetailResponse(
        generated_at=datetime.now(timezone.utc),
        run=model_run_row(run),
        predictions=[model_run_prediction_row(prediction) for prediction in predictions],
    )


@router.get("/model/performance", response_model=ModelPerformanceResponse)
def get_model_performance(db: Session = Depends(get_db)) -> ModelPerformanceResponse:
    generated_at = datetime.now(timezone.utc)
    comparison = metric_comparison(db)
    best_model_key = _best_model_key(comparison)
    scored_count = scored_prediction_count(db)
    warnings = model_warnings(db, scored_count=scored_count)
    warnings.extend(baseline_performance_warnings(comparison, best_model_key))
    return ModelPerformanceResponse(
        generated_at=generated_at,
        summary=ModelPerformanceSummary(
            scored_predictions=scored_count,
            best_model_key=best_model_key,
            warnings_count=len(warnings),
        ),
        model_comparison=comparison,
        rolling_metrics=rolling_metrics(db),
        best_calls=prediction_calls(db, best=True),
        worst_calls=prediction_calls(db, best=False),
        warnings=warnings,
    )


@router.get("/model/drift", response_model=ModelDriftResponse)
def get_model_drift(db: Session = Depends(get_db)) -> ModelDriftResponse:
    metrics = db.scalars(
        select(ModelMetric).order_by(
            ModelMetric.metric_name.asc(),
            ModelMetric.window_end.desc(),
            ModelMetric.computed_at.desc(),
        )
    ).all()
    rows: list[ModelDriftMetric] = []
    for metric_name in sorted({metric.metric_name for metric in metrics}):
        metric_rows = [metric for metric in metrics if metric.metric_name == metric_name]
        latest = metric_rows[0] if metric_rows else None
        previous = metric_rows[1] if len(metric_rows) > 1 else None
        rows.append(
            ModelDriftMetric(
                metric_name=metric_name,
                latest_value=latest.metric_value if latest is not None else None,
                previous_value=previous.metric_value if previous is not None else None,
                delta=(
                    latest.metric_value - previous.metric_value
                    if latest is not None and previous is not None
                    else None
                ),
                sample_count=latest.sample_count if latest is not None else 0,
            )
        )
    warnings = model_warnings(db)
    warnings.extend(calibration_drift_warnings(metrics))
    prediction_rows, prediction_warnings = prediction_distribution_drift(db)
    feature_rows, feature_warnings = feature_distribution_drift(db)
    rows.extend(prediction_rows)
    rows.extend(feature_rows)
    warnings.extend(prediction_warnings)
    warnings.extend(feature_warnings)
    if not rows:
        warnings.append(
            ModelWarning(
                severity="info",
                code="drift_metrics_unavailable",
                message="No model metric windows are stored yet for drift comparison.",
            )
        )
    return ModelDriftResponse(
        generated_at=datetime.now(timezone.utc),
        metrics=rows,
        warnings=warnings,
    )


def calibration_drift_warnings(metrics: list[ModelMetric]) -> list[ModelWarning]:
    warnings: list[ModelWarning] = []
    thresholds = {
        "log_loss": 0.05,
        "brier_score": 0.05,
        "ranked_probability_score": 0.05,
    }
    for metric_name, threshold in thresholds.items():
        metric_rows = [
            metric
            for metric in metrics
            if metric.metric_name == metric_name and metric.model_key in {"active_model", "blender_v2"}
        ]
        metric_rows.sort(key=lambda metric: (metric.window_end, metric.computed_at), reverse=True)
        if len(metric_rows) < 2:
            continue
        latest, previous = metric_rows[0], metric_rows[1]
        delta = latest.metric_value - previous.metric_value
        if delta > threshold:
            warnings.append(
                ModelWarning(
                    severity="warning",
                    code="calibration_window_drift",
                    message=f"{metric_name} worsened versus the prior monitoring window.",
                    metric_name=metric_name,
                    metric_value=delta,
                    threshold=threshold,
                )
            )
    return warnings


def prediction_distribution_drift(db: Session) -> tuple[list[ModelDriftMetric], list[ModelWarning]]:
    predictions = list(reversed(db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.prediction_type != "historical_backtest")
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.desc())
        .limit(MAX_DRIFT_ROWS)
    ).all()))
    previous, latest = split_monitoring_windows(predictions)
    rows: list[ModelDriftMetric] = []
    warnings: list[ModelWarning] = []
    if not previous or not latest:
        return rows, warnings
    drifted = False
    for field_name in ("p_home", "p_draw", "p_away"):
        previous_values = [float(getattr(prediction, field_name)) for prediction in previous]
        latest_values = [float(getattr(prediction, field_name)) for prediction in latest]
        psi = population_stability_index(previous_values, latest_values)
        ks = kolmogorov_smirnov_stat(previous_values, latest_values)
        rows.append(
            ModelDriftMetric(
                metric_name=f"prediction_psi:{field_name}",
                latest_value=psi,
                previous_value=None,
                delta=psi,
                sample_count=len(previous_values) + len(latest_values),
            )
        )
        rows.append(
            ModelDriftMetric(
                metric_name=f"prediction_ks:{field_name}",
                latest_value=ks,
                previous_value=None,
                delta=ks,
                sample_count=len(previous_values) + len(latest_values),
            )
        )
        drifted = drifted or psi > 0.20 or ks > 0.35
    if drifted:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="prediction_distribution_drift",
                message="Prediction probability distribution shifted versus the prior monitoring window.",
                metric_name="prediction_distribution_drift",
                threshold=0.20,
            )
        )
    return rows, warnings


def feature_distribution_drift(db: Session) -> tuple[list[ModelDriftMetric], list[ModelWarning]]:
    snapshots = list(reversed(db.scalars(
        select(MatchFeatureSnapshot).order_by(
            MatchFeatureSnapshot.prediction_time_utc.desc(),
            MatchFeatureSnapshot.id.desc(),
        )
        .limit(MAX_DRIFT_ROWS)
    ).all()))
    previous, latest = split_monitoring_windows(snapshots)
    rows: list[ModelDriftMetric] = []
    warnings: list[ModelWarning] = []
    if not previous or not latest:
        return rows, warnings
    feature_names = (
        "lineup_chemistry_diff",
        "style_matchup_diff",
        "chemistry_matchup_diff",
        "attack_vs_defense_value_diff",
        "midfield_control_diff",
        "gk_shot_stopping_diff",
    )
    drifted = False
    for feature_name in feature_names:
        previous_values = finite_values(getattr(snapshot, feature_name, None) for snapshot in previous)
        latest_values = finite_values(getattr(snapshot, feature_name, None) for snapshot in latest)
        if not previous_values or not latest_values:
            continue
        psi = population_stability_index(previous_values, latest_values)
        ks = kolmogorov_smirnov_stat(previous_values, latest_values)
        rows.append(
            ModelDriftMetric(
                metric_name=f"feature_psi:{feature_name}",
                latest_value=psi,
                previous_value=None,
                delta=psi,
                sample_count=len(previous_values) + len(latest_values),
            )
        )
        rows.append(
            ModelDriftMetric(
                metric_name=f"feature_ks:{feature_name}",
                latest_value=ks,
                previous_value=None,
                delta=ks,
                sample_count=len(previous_values) + len(latest_values),
            )
        )
        drifted = drifted or psi > 0.20 or ks > 0.35
    if drifted:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="feature_distribution_drift",
                message="Feature distribution shifted versus the prior monitoring window.",
                metric_name="feature_distribution_drift",
                threshold=0.20,
            )
        )
    return rows, warnings


def split_monitoring_windows(rows: list[object]) -> tuple[list[object], list[object]]:
    if len(rows) < 2:
        return [], []
    midpoint = max(1, len(rows) // 2)
    return rows[:midpoint], rows[midpoint:]


def population_stability_index(previous: list[float], latest: list[float], *, bins: int = 10) -> float:
    previous = finite_values(previous)
    latest = finite_values(latest)
    if not previous or not latest:
        return 0.0
    lower = min(previous + latest)
    upper = max(previous + latest)
    if lower == upper:
        return 0.0
    bucket_count = max(2, min(bins, len(previous) + len(latest)))
    width = (upper - lower) / bucket_count
    epsilon = 1e-6
    total = 0.0
    for index in range(bucket_count):
        start = lower + index * width
        end = upper if index == bucket_count - 1 else start + width
        previous_share = bucket_share(previous, start=start, end=end, include_end=index == bucket_count - 1)
        latest_share = bucket_share(latest, start=start, end=end, include_end=index == bucket_count - 1)
        previous_share = max(epsilon, previous_share)
        latest_share = max(epsilon, latest_share)
        total += (latest_share - previous_share) * log(latest_share / previous_share)
    return round(total, 6)


def kolmogorov_smirnov_stat(previous: list[float], latest: list[float]) -> float:
    previous = sorted(finite_values(previous))
    latest = sorted(finite_values(latest))
    if not previous or not latest:
        return 0.0
    points = sorted(set(previous + latest))
    max_gap = 0.0
    for point in points:
        previous_cdf = sum(1 for value in previous if value <= point) / len(previous)
        latest_cdf = sum(1 for value in latest if value <= point) / len(latest)
        max_gap = max(max_gap, abs(latest_cdf - previous_cdf))
    return round(max_gap, 6)


def bucket_share(values: list[float], *, start: float, end: float, include_end: bool) -> float:
    if include_end:
        count = sum(1 for value in values if start <= value <= end)
    else:
        count = sum(1 for value in values if start <= value < end)
    return count / len(values) if values else 0.0


def finite_values(values: Iterable[object]) -> list[float]:
    numeric: list[float] = []
    for value in values:
        if isinstance(value, bool):
            candidate = 1.0 if value else 0.0
        elif isinstance(value, (int, float)):
            candidate = float(value)
        else:
            continue
        if isfinite(candidate):
            numeric.append(candidate)
    return numeric


@router.get("/model/feature-importance", response_model=ModelFeatureImportanceResponse)
def get_model_feature_importance(db: Session = Depends(get_db)) -> ModelFeatureImportanceResponse:
    artifact = db.scalars(
        select(ModelArtifact)
        .where(ModelArtifact.model_key == "blender_v2", ModelArtifact.status == "promoted")
        .order_by(ModelArtifact.promoted_at.desc().nullslast(), ModelArtifact.created_at.desc())
    ).first()
    if artifact is not None:
        rows = feature_importance_rows_from_artifact(artifact)
        if rows:
            return ModelFeatureImportanceResponse(
                generated_at=datetime.now(timezone.utc),
                features=rows,
                warnings=[],
            )
    return ModelFeatureImportanceResponse(
        generated_at=datetime.now(timezone.utc),
        features=[
            ModelFeatureImportanceRow(
                feature_name="elo",
                feature_group="team_strength",
                weight=ELO_WEIGHT,
                included_in_active_model=True,
                source="fixed_blend",
                artifact_version="wdl_snapshot_v0",
                model_key="fixed_elo_poisson",
                feature_version="stage5_chemistry_matchup_v0",
                importance_type="fixed_weight",
                rank=1,
                raw_value=ELO_WEIGHT,
                normalized_importance=ELO_WEIGHT,
                validation_lift={"status": "pending_walk_forward"},
            ),
            ModelFeatureImportanceRow(
                feature_name="poisson_score_model",
                feature_group="goal_generation",
                weight=POISSON_WEIGHT,
                included_in_active_model=True,
                source="fixed_blend",
                artifact_version="wdl_snapshot_v0",
                model_key="fixed_elo_poisson",
                feature_version="stage5_chemistry_matchup_v0",
                importance_type="fixed_weight",
                rank=2,
                raw_value=POISSON_WEIGHT,
                normalized_importance=POISSON_WEIGHT,
                validation_lift={"status": "pending_walk_forward"},
            ),
            ModelFeatureImportanceRow(
                feature_name="lineup",
                feature_group="player_layer",
                weight=0.0,
                included_in_active_model=False,
                source="snapshot_explanation",
                validation_lift={"status": "pending_walk_forward"},
            ),
            ModelFeatureImportanceRow(
                feature_name="chemistry",
                feature_group="player_relationships",
                weight=0.0,
                included_in_active_model=False,
                source="snapshot_explanation",
                validation_lift={"status": "pending_walk_forward"},
            ),
            ModelFeatureImportanceRow(
                feature_name="matchup",
                feature_group="opponent_interaction",
                weight=0.0,
                included_in_active_model=False,
                source="snapshot_explanation",
                validation_lift={"status": "pending_walk_forward"},
            ),
        ],
        warnings=[
            ModelWarning(
                severity="info",
                code="fixed_blend_no_trained_importance",
                message="Feature weights describe the current fixed blend; trained model importance is not available yet.",
            )
        ],
    )


def feature_importance_rows_from_artifact(artifact: ModelArtifact) -> list[ModelFeatureImportanceRow]:
    path = Path(artifact.path)
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return []
    lightgbm = payload.get("lightgbm")
    if not isinstance(lightgbm, dict):
        return []
    model = lightgbm.get("model")
    if not isinstance(model, dict):
        return []
    importances = model.get("feature_importances")
    if not isinstance(importances, dict):
        return []
    numeric = {
        str(feature_name): float(value)
        for feature_name, value in importances.items()
        if isinstance(value, (int, float))
    }
    total = sum(max(0.0, value) for value in numeric.values()) or 1.0
    rows = [
        ModelFeatureImportanceRow(
            feature_name=feature_name,
            feature_group=feature_group_for_importance(feature_name),
            weight=round(max(0.0, value) / total, 6),
            included_in_active_model=True,
            source="lightgbm_gain",
            artifact_version=artifact.model_version,
            model_key="lightgbm_multiclass",
            feature_version=artifact.feature_version,
            importance_type="gain",
            rank=index,
            raw_value=value,
            normalized_importance=round(max(0.0, value) / total, 6),
            validation_lift=validation_lift_for_importance(payload, "lightgbm_multiclass"),
        )
        for index, (feature_name, value) in enumerate(
            sorted(numeric.items(), key=lambda item: (-item[1], item[0])),
            start=1,
        )
        if value > 0
    ]
    lightgbm_weight = float(payload.get("lightgbm_weight") or 0.0)
    feature_blender_weight = float(payload.get("feature_blender_weight") or 0.0)
    rows.insert(
        0,
        ModelFeatureImportanceRow(
            feature_name="lightgbm_multiclass",
            feature_group="model_blend",
            weight=lightgbm_weight,
            included_in_active_model=True,
            source="blender_v2_weight",
            artifact_version=artifact.model_version,
            model_key="blender_v2",
            feature_version=artifact.feature_version,
            importance_type="blend_weight",
            rank=1,
            raw_value=lightgbm_weight,
            normalized_importance=lightgbm_weight,
            validation_lift=validation_lift_for_importance(payload, "lightgbm_multiclass"),
        ),
    )
    rows.insert(
        1,
        ModelFeatureImportanceRow(
            feature_name="feature_blender_v1",
            feature_group="model_blend",
            weight=feature_blender_weight,
            included_in_active_model=True,
            source="blender_v2_weight",
            artifact_version=artifact.model_version,
            model_key="blender_v2",
            feature_version=artifact.feature_version,
            importance_type="blend_weight",
            rank=2,
            raw_value=feature_blender_weight,
            normalized_importance=feature_blender_weight,
            validation_lift=validation_lift_for_importance(payload, "feature_blender_v1"),
        ),
    )
    return rows


def validation_lift_for_importance(
    payload: dict[str, object],
    model_key: str,
) -> dict[str, object]:
    if model_key == "feature_blender_v1":
        feature_blender = payload.get("feature_blender")
        if isinstance(feature_blender, dict):
            lifts = feature_blender.get("validation_lifts")
            if isinstance(lifts, dict):
                key = feature_blender_validation_key(feature_blender)
                lift = lifts.get(key)
                if isinstance(lift, dict):
                    return dict(lift)
    if model_key == "lightgbm_multiclass":
        selection = payload.get("ensemble_selection")
        if isinstance(selection, dict):
            return {
                "status": "measured",
                "method": selection.get("method", "grid_search_log_loss"),
                "selected_lightgbm_weight": selection.get("selected_lightgbm_weight"),
            }
    return {"status": "pending_walk_forward"}


def feature_blender_validation_key(payload: dict[str, object]) -> str:
    groups = payload.get("promoted_feature_groups")
    if isinstance(groups, list) and groups:
        return "learned_blender:" + "+".join(str(group) for group in groups)
    return "learned_calibrator"


def feature_group_for_importance(feature_name: str) -> str:
    if "rating" in feature_name or "elo" in feature_name:
        return "rating"
    if "xg" in feature_name or "shots" in feature_name or "pressing" in feature_name:
        return "recent_team_stats"
    if "lineup" in feature_name or "xi_value" in feature_name or "gk_value" in feature_name:
        return "lineup_quality"
    if "chemistry" in feature_name or "spine" in feature_name or "formation_stability" in feature_name:
        return "chemistry"
    if "matchup" in feature_name or "transition" in feature_name or "set_piece" in feature_name:
        return "matchup"
    if "standing" in feature_name or "must_win" in feature_name or "rotation" in feature_name:
        return "tournament_context"
    if "venue" in feature_name or "travel" in feature_name or "timezone" in feature_name:
        return "venue_travel"
    if "consensus" in feature_name:
        return "benchmark_only"
    return "model_feature"


@router.get("/model/disagreements", response_model=ModelDisagreementsResponse)
def get_model_disagreements(db: Session = Depends(get_db)) -> ModelDisagreementsResponse:
    predictions = db.scalars(
        select(MatchPrediction).order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.asc())
    ).all()
    items: list[ModelDisagreementRow] = []
    for prediction in predictions:
        for component in prediction.components:
            if component.component_name not in {"elo", "poisson_score_model"}:
                continue
            gap = 0.5 * (
                abs(prediction.p_home - component.p_home)
                + abs(prediction.p_draw - component.p_draw)
                + abs(prediction.p_away - component.p_away)
            )
            items.append(model_disagreement_row(prediction, component, gap))
    items.sort(key=lambda row: (-row.gap, row.kickoff_at, row.match_id, row.baseline))
    warnings: list[ModelWarning] = []
    if not items:
        warnings.append(
            ModelWarning(
                severity="info",
                code="disagreements_unavailable",
                message="No baseline components are stored yet for disagreement analysis.",
            )
        )
    return ModelDisagreementsResponse(
        generated_at=datetime.now(timezone.utc),
        items=items[:25],
        warnings=warnings,
    )


@router.get("/model/calibration", response_model=ModelCalibrationResponse)
def get_model_calibration(db: Session = Depends(get_db)) -> ModelCalibrationResponse:
    generated_at = datetime.now(timezone.utc)
    records = calibration_records(scored_predictions(db))
    buckets = classwise_calibration_buckets(records, bucket_count=10)
    confidence_buckets = confidence_bucket_summary(records)
    warnings = model_warnings(db)
    return ModelCalibrationResponse(
        generated_at=generated_at,
        sample_count=len(records),
        draw_calibration_error=draw_calibration_error(records, bucket_count=10),
        classwise_buckets=[
            CalibrationBucketView(
                outcome_class=bucket.outcome_class,
                bucket_index=bucket.bucket_index,
                label=bucket.label,
                lower_bound=bucket.lower_bound,
                upper_bound=bucket.upper_bound,
                count=bucket.count,
                avg_predicted=bucket.avg_predicted,
                observed_rate=bucket.observed_rate,
                calibration_error=bucket.calibration_error,
            )
            for bucket in buckets
        ],
        confidence_buckets=[
            ConfidenceBucketView(
                label=bucket.label,
                lower_bound=bucket.lower_bound,
                upper_bound=bucket.upper_bound,
                count=bucket.count,
                accuracy=bucket.accuracy,
                avg_confidence=bucket.avg_confidence,
                avg_log_loss=bucket.avg_log_loss,
                avg_brier_score=bucket.avg_brier_score,
            )
            for bucket in confidence_buckets
        ],
        warnings=warnings,
    )


def model_run_row(run: PredictionRun) -> ModelRunRow:
    return ModelRunRow(
        run_id=run.id,
        model_version=run.model_version,
        feature_version=run.feature_version,
        calibration_version=run.calibration_version,
        started_at=run.started_at,
        completed_at=run.completed_at,
        status=run.status,
        predictions_count=len(run.predictions),
        metadata=run.metadata_json,
    )


def model_run_prediction_row(prediction: MatchPrediction) -> ModelRunPredictionRow:
    match: Match = prediction.match
    return ModelRunPredictionRow(
        prediction_id=prediction.id,
        match_id=prediction.match_id,
        home_team=match.home_team.canonical_name,
        away_team=match.away_team.canonical_name,
        kickoff_at=match.kickoff_at,
        probabilities=ProbabilityTripletView(
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
        ),
        predicted_class=prediction.predicted_class,  # type: ignore[arg-type]
        confidence=prediction.confidence,
        status=prediction.status,
    )


def scored_predictions(db: Session) -> list[MatchPrediction]:
    return db.scalars(
        scored_prediction_query()
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.asc())
        .limit(MAX_DASHBOARD_SCORING_ROWS)
    ).all()


def scored_prediction_query():
    return select(MatchPrediction).where(
        MatchPrediction.prediction_type != "historical_backtest",
        MatchPrediction.result_wdl.is_not(None),
        MatchPrediction.log_loss.is_not(None),
        MatchPrediction.brier_score.is_not(None),
        MatchPrediction.ranked_probability_score.is_not(None),
    )


def scored_prediction_count(db: Session) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(scored_prediction_query().subquery())
        )
        or 0
    )


def metric_comparison(db: Session) -> list[MetricComparisonRow]:
    metrics = db.scalars(
        select(ModelMetric).order_by(
            ModelMetric.model_key.asc(),
            ModelMetric.computed_at.desc(),
            ModelMetric.window_end.desc(),
            ModelMetric.metric_name.asc(),
            ModelMetric.id.asc(),
        )
    ).all()
    rows: list[MetricComparisonRow] = []
    for model_key in (
        "active_model",
        "fixed_elo_poisson",
        "elo_only",
        "poisson_only",
        "poisson_dixon_coles_only",
        "feature_blender_v1",
        "lightgbm_multiclass",
        "blender_v2",
    ):
        model_metrics = [metric for metric in metrics if metric.model_key == model_key]
        if not model_metrics:
            continue
        latest_by_name: dict[str, ModelMetric] = {}
        for metric in model_metrics:
            latest_by_name.setdefault(metric.metric_name, metric)
        comparison_metric = latest_by_name.get("log_loss") or model_metrics[0]
        rows.append(
            MetricComparisonRow(
                model_key=model_key,
                label=MODEL_LABELS.get(model_key, model_key),
                model_version=comparison_metric.model_version,
                calibration_version=comparison_metric.calibration_version,
                sample_count=max(metric.sample_count for metric in latest_by_name.values()),
                metrics={
                    metric.metric_name: metric.metric_value
                    for metric in latest_by_name.values()
                },
            )
        )
    return rows


def rolling_metrics(db: Session) -> list[RollingMetricRow]:
    metrics = db.scalars(
        select(ModelMetric).order_by(
            ModelMetric.window_end.asc(),
            ModelMetric.model_key.asc(),
            ModelMetric.metric_name.asc(),
        )
    ).all()
    return [
        RollingMetricRow(
            model_key=metric.model_key,
            metric_name=metric.metric_name,
            metric_value=metric.metric_value,
            sample_count=metric.sample_count,
            window_start=metric.window_start,
            window_end=metric.window_end,
        )
        for metric in metrics
    ]


def prediction_calls(db: Session, *, best: bool, limit: int = 5) -> list[PredictionCall]:
    order = MatchPrediction.log_loss.asc() if best else MatchPrediction.log_loss.desc()
    predictions = db.scalars(
        scored_prediction_query()
        .order_by(order, MatchPrediction.predicted_at.desc(), MatchPrediction.id.asc())
        .limit(limit)
    ).all()
    return [_prediction_call(prediction) for prediction in predictions]


def calibration_records(
    predictions: Iterable[MatchPrediction],
) -> list[CalibrationRecord]:
    return [
        CalibrationRecord(
            ProbabilityTriplet(prediction.p_home, prediction.p_draw, prediction.p_away),
            prediction.result_wdl,  # type: ignore[arg-type]
        )
        for prediction in predictions
        if prediction.result_wdl is not None
    ]


def model_warnings(db: Session, *, scored_count: int | None = None) -> list[ModelWarning]:
    scored_count = scored_prediction_count(db) if scored_count is None else scored_count
    predictions = scored_predictions(db)
    warnings: list[ModelWarning] = []
    if scored_count < 20:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="small_sample",
                message="Calibration sample is small; treat bucket diagnostics as directional.",
                metric_name="scored_predictions",
                metric_value=float(scored_count),
            )
        )
    records = calibration_records(predictions)
    draw_error = draw_calibration_error(records, bucket_count=10) if records else 0.0
    if draw_error > 0.05:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="draw_calibration_error",
                message="Draw calibration is outside the target tolerance.",
                metric_name="draw_calibration_error",
                metric_value=draw_error,
            )
        )
    if not any(prediction.result_wdl == "D" for prediction in predictions):
        warnings.append(
            ModelWarning(
                severity="info",
                code="no_draw_results",
                message="No scored draw results are available yet, so draw calibration is underpowered.",
            )
        )
    return warnings


def baseline_performance_warnings(
    comparison: list[MetricComparisonRow],
    best_model_key: str | None,
) -> list[ModelWarning]:
    if best_model_key != "elo_only":
        return []
    rows = {row.model_key: row for row in comparison}
    active_row = rows.get("active_model")
    elo_row = rows.get("elo_only")
    if active_row is None or elo_row is None:
        return []
    active_log_loss = active_row.metrics.get("log_loss")
    elo_log_loss = elo_row.metrics.get("log_loss")
    if active_log_loss is None or elo_log_loss is None or active_log_loss <= elo_log_loss:
        return []
    return [
        ModelWarning(
            severity="warning",
            code="active_underperforms_baseline",
            message=(
                "Active advanced model underperforms Elo baseline on latest log loss "
                "and should not be treated as healthy without caveats."
            ),
            metric_name="log_loss",
            metric_value=active_log_loss,
        )
    ]


def _prediction_call(prediction: MatchPrediction) -> PredictionCall:
    match = prediction.match
    return PredictionCall(
        prediction_id=prediction.id,
        match_id=prediction.match_id,
        home_team=match.home_team.canonical_name,
        away_team=match.away_team.canonical_name,
        kickoff_at=match.kickoff_at,
        predicted_class=prediction.predicted_class,  # type: ignore[arg-type]
        result_wdl=prediction.result_wdl,  # type: ignore[arg-type]
        confidence=prediction.confidence,
        top_probability=max(prediction.p_home, prediction.p_draw, prediction.p_away),
        log_loss=prediction.log_loss or 0.0,
        brier_score=prediction.brier_score or 0.0,
        ranked_probability_score=prediction.ranked_probability_score or 0.0,
    )


def _best_model_key(comparison: list[MetricComparisonRow]) -> str | None:
    if not comparison:
        return None
    return min(
        comparison,
        key=lambda row: row.metrics.get("log_loss", float("inf")),
    ).model_key


def competition_ref(competition: Competition) -> CompetitionRef:
    return CompetitionRef(
        id=competition.id,
        slug=competition.slug,
        name=competition.name,
    )


def world_cup_2026_competition(db: Session) -> Competition | None:
    competitions = db.scalars(select(Competition).order_by(Competition.name.asc())).all()
    candidates = [
        competition
        for competition in competitions
        if any(season.season_key == "2026" or season.name == "2026" for season in competition.seasons)
    ]
    if not candidates:
        candidates = competitions

    def score(competition: Competition) -> tuple[int, str]:
        label = f"{competition.slug} {competition.name}".lower()
        value = 0
        if "fifa" in label:
            value += 6
        if "world" in label and "cup" in label:
            value += 6
        if "wc26" in label or "2026" in label:
            value += 5
        if competition.team_type == "national":
            value += 2
        return (-value, competition.name)

    ranked = sorted(candidates, key=score)
    if not ranked:
        return None
    best = ranked[0]
    best_label = f"{best.slug} {best.name}".lower()
    if any(token in best_label for token in ("world cup", "fifa", "wc26", "2026")):
        return best
    return None


def latest_prediction_run(db: Session) -> PredictionRun | None:
    return db.scalars(
        select(PredictionRun)
        .where(PredictionRun.run_kind == "live")
        .order_by(PredictionRun.started_at.desc(), PredictionRun.id.desc())
    ).first()


def current_world_cup_slate(db: Session, *, competition_id: str) -> list[Match]:
    return db.scalars(
        select(Match)
        .where(Match.competition_id == competition_id, Match.status == "scheduled")
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()


def latest_predictions_by_match(
    db: Session,
    matches: list[Match],
) -> dict[str, MatchPrediction]:
    match_ids = [match.id for match in matches]
    if not match_ids:
        return {}
    current_predictions = db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id.in_(match_ids))
        .where(
            MatchPrediction.prediction_type != "historical_backtest",
            MatchPrediction.status == "current",
        )
        .order_by(
            MatchPrediction.match_id.asc(),
            MatchPrediction.predicted_at.desc(),
            MatchPrediction.id.desc(),
        )
    ).all()
    latest: dict[str, MatchPrediction] = {}
    for prediction in current_predictions:
        latest.setdefault(prediction.match_id, prediction)
    missing_match_ids = [match_id for match_id in match_ids if match_id not in latest]
    if not missing_match_ids:
        return latest
    fallback_predictions = db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id.in_(missing_match_ids))
        .where(MatchPrediction.prediction_type != "historical_backtest")
        .order_by(
            MatchPrediction.match_id.asc(),
            MatchPrediction.predicted_at.desc(),
            MatchPrediction.id.desc(),
        )
    ).all()
    for prediction in fallback_predictions:
        latest.setdefault(prediction.match_id, prediction)
    return latest


def prediction_coverage(
    scheduled_matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
) -> ModelPredictionCoverage:
    total = len(scheduled_matches)
    predicted = sum(1 for match in scheduled_matches if match.id in latest_predictions)
    missing = total - predicted
    return ModelPredictionCoverage(
        total_scheduled=total,
        predicted_scheduled=predicted,
        missing_scheduled=missing,
        coverage_rate=round(predicted / total, 6) if total else 0.0,
    )


def prediction_distribution(
    scheduled_matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
    db: Session,
) -> ModelPredictionDistribution:
    predictions = [
        latest_predictions[match.id]
        for match in scheduled_matches
        if match.id in latest_predictions
    ]
    top_probabilities = [
        max(prediction.p_home, prediction.p_draw, prediction.p_away)
        for prediction in predictions
    ]
    confidence_counts = {"low": 0, "medium": 0, "high": 0}
    for prediction in predictions:
        if prediction.confidence in confidence_counts:
            confidence_counts[prediction.confidence] += 1
    return ModelPredictionDistribution(
        scheduled_prediction_count=len(predictions),
        average_top_probability=(
            round(sum(top_probabilities) / len(top_probabilities), 6)
            if top_probabilities
            else None
        ),
        confidence_counts=confidence_counts,
        duplicate_current_prediction_count=duplicate_current_prediction_count(
            db,
            match_ids=[match.id for match in scheduled_matches],
        ),
    )


def duplicate_current_prediction_count(db: Session, *, match_ids: list[str]) -> int:
    if not match_ids:
        return 0
    grouped = (
        select(
            MatchPrediction.match_id.label("match_id"),
            MatchPrediction.prediction_type.label("prediction_type"),
            func.count().label("current_count"),
        )
        .where(
            MatchPrediction.match_id.in_(match_ids),
            MatchPrediction.status == "current",
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .group_by(MatchPrediction.match_id, MatchPrediction.prediction_type)
        .having(func.count() > 1)
        .subquery()
    )
    counts = db.scalars(select(grouped.c.current_count)).all()
    return sum(int(count) - 1 for count in counts)


def calibration_mismatch(
    latest_run: PredictionRun | None,
    db: Session,
) -> ModelCalibrationMismatch:
    latest_trained = latest_eligible_calibration_run(db)
    run_calibration = latest_run.calibration_version if latest_run is not None else None
    trained_calibration = (
        latest_trained.calibration_version if latest_trained is not None else None
    )
    if latest_run is None:
        return ModelCalibrationMismatch(
            is_mismatch=True,
            latest_run_calibration=None,
            latest_trained_calibration=trained_calibration,
            severity="critical",
            message="No prediction run is available for the current World Cup 2026 slate.",
        )
    if trained_calibration is None:
        return ModelCalibrationMismatch(
            is_mismatch=True,
            latest_run_calibration=run_calibration,
            latest_trained_calibration=None,
            severity="critical",
            message="No trained calibration is available; publication readiness is blocked.",
        )
    is_mismatch = (
        run_calibration is not None
        and trained_calibration is not None
        and run_calibration != trained_calibration
    )
    if is_mismatch:
        return ModelCalibrationMismatch(
            is_mismatch=True,
            latest_run_calibration=run_calibration,
            latest_trained_calibration=trained_calibration,
            severity="critical",
            message=(
                "Current tournament slate uses stale calibration while a newer trained "
                "calibration is available; publication readiness is blocked."
            ),
        )
    message = "Current tournament predictions use the latest trained calibration."
    return ModelCalibrationMismatch(
        is_mismatch=False,
        latest_run_calibration=run_calibration,
        latest_trained_calibration=trained_calibration,
        severity="info",
        message=message,
    )


def current_slate_disagreements(
    predictions: list[MatchPrediction],
    *,
    limit: int,
) -> list[ModelDisagreementRow]:
    items: list[ModelDisagreementRow] = []
    for prediction in predictions:
        for component in prediction.components:
            if component.component_name not in {"elo", "poisson_score_model"}:
                continue
            gap = 0.5 * (
                abs(prediction.p_home - component.p_home)
                + abs(prediction.p_draw - component.p_draw)
                + abs(prediction.p_away - component.p_away)
            )
            items.append(model_disagreement_row(prediction, component, gap))
    items.sort(key=lambda row: (-row.gap, row.kickoff_at, row.match_id, row.baseline))
    return items[:limit]


def model_disagreement_row(
    prediction: MatchPrediction,
    component,
    gap: float,
) -> ModelDisagreementRow:
    model_probabilities = {
        "H": prediction.p_home,
        "D": prediction.p_draw,
        "A": prediction.p_away,
    }
    baseline_probabilities = {
        "H": component.p_home,
        "D": component.p_draw,
        "A": component.p_away,
    }
    largest_delta_class = max(
        model_probabilities,
        key=lambda outcome: abs(model_probabilities[outcome] - baseline_probabilities[outcome]),
    )
    model_top_class = max(model_probabilities, key=model_probabilities.get)
    baseline_top_class = max(baseline_probabilities, key=baseline_probabilities.get)
    baseline_label = component.component_name.replace("_", " ")
    direction = (
        "and changes the top class"
        if model_top_class != baseline_top_class
        else f"mostly on {PROBABILITY_CLASS_LABELS[largest_delta_class]} probability"
    )
    return ModelDisagreementRow(
        match_id=prediction.match_id,
        home_team=prediction.match.home_team.canonical_name,
        away_team=prediction.match.away_team.canonical_name,
        kickoff_at=prediction.match.kickoff_at,
        disagreement_type="model_vs_baseline",
        baseline=component.component_name,
        gap=round(gap, 6),
        largest_delta_class=largest_delta_class,  # type: ignore[arg-type]
        model_top_class=model_top_class,  # type: ignore[arg-type]
        baseline_top_class=baseline_top_class,  # type: ignore[arg-type]
        review_label="Review candidate",
        review_reason=(
            f"Final model differs from {baseline_label} by {gap:.1%} {direction}; "
            "inspect calibration and component drivers before treating confidence as stable."
        ),
        model_probabilities=ProbabilityTripletView(
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
        ),
        baseline_probabilities=ProbabilityTripletView(
            p_home=component.p_home,
            p_draw=component.p_draw,
            p_away=component.p_away,
        ),
    )


def stale_input_rows(
    db: Session,
    *,
    scheduled_matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
    latest_run: PredictionRun | None,
) -> list[ModelStaleInputRow]:
    prediction_ids = [prediction.id for prediction in latest_predictions.values()]
    lineup_prediction_ids = set(
        db.scalars(
            select(LineupFeatureSnapshot.match_prediction_id).where(
                LineupFeatureSnapshot.match_prediction_id.in_(prediction_ids)
            )
        ).all()
    ) if prediction_ids else set()
    feature_prediction_ids = set(
        db.scalars(
            select(MatchFeatureSnapshot.match_prediction_id).where(
                MatchFeatureSnapshot.match_prediction_id.in_(prediction_ids)
            )
        ).all()
    ) if prediction_ids else set()
    rows: list[ModelStaleInputRow] = []
    for match in scheduled_matches:
        prediction = latest_predictions.get(match.id)
        if prediction is None:
            rows.append(
                stale_input_row(
                    match,
                    code="prediction_missing",
                    severity="critical",
                    input_name="Prediction snapshot",
                    message="Scheduled World Cup fixture has no current prediction.",
                )
            )
            continue
        if latest_run is not None and prediction.prediction_run_id != latest_run.id:
            rows.append(
                stale_input_row(
                    match,
                    code="prediction_run_stale",
                    severity="warning",
                    input_name="Prediction run",
                    message="Fixture prediction was not produced by the latest tournament run.",
                )
            )
        if prediction.id not in lineup_prediction_ids:
            rows.append(
                stale_input_row(
                    match,
                    code="lineup_snapshot_missing",
                    severity="warning",
                    input_name="Lineup snapshot",
                    message="Current prediction is missing lineup inputs.",
                )
            )
        if prediction.id not in feature_prediction_ids:
            rows.append(
                stale_input_row(
                    match,
                    code="feature_snapshot_missing",
                    severity="warning",
                    input_name="Chemistry and matchup features",
                    message="Current prediction is missing chemistry or matchup feature inputs.",
                )
            )
    return sorted(rows, key=lambda row: (row.kickoff_at, row.severity, row.code, row.match_id))


def stale_input_row(
    match: Match,
    *,
    code: str,
    severity: str,
    input_name: str,
    message: str,
) -> ModelStaleInputRow:
    return ModelStaleInputRow(
        match_id=match.id,
        home_team=match.home_team.canonical_name,
        away_team=match.away_team.canonical_name,
        kickoff_at=match.kickoff_at,
        code=code,
        severity=severity,  # type: ignore[arg-type]
        input_name=input_name,
        message=message,
    )


def summary_warnings(
    coverage: ModelPredictionCoverage,
    mismatch: ModelCalibrationMismatch,
    stale_inputs: list[ModelStaleInputRow],
) -> list[ModelWarning]:
    warnings: list[ModelWarning] = []
    if coverage.missing_scheduled:
        warnings.append(
            ModelWarning(
                severity="critical",
                code="prediction_coverage_incomplete",
                message=(
                    f"{coverage.missing_scheduled} scheduled World Cup fixtures are missing "
                    "current predictions."
                ),
                metric_name="prediction_coverage",
                metric_value=coverage.coverage_rate,
            )
        )
    if mismatch.is_mismatch:
        warnings.append(
            ModelWarning(
                severity=mismatch.severity,
                code="calibration_mismatch",
                message=mismatch.message,
            )
        )
    if stale_inputs:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="stale_tournament_inputs",
                message=f"{len(stale_inputs)} current-slate input issues need operator review.",
                metric_name="stale_inputs",
                metric_value=float(len(stale_inputs)),
            )
        )
    return warnings
