from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import ModelArtifact, ModelMetric
from app.training.lightgbm_quarantine import (
    LIGHTGBM_QUARANTINE_MODEL_KEYS,
    decide_lightgbm_quarantine,
)


@dataclass(frozen=True)
class CandidateEvaluationResult:
    status: str
    candidate_version: str | None
    metric_count: int
    warning: str | None
    gate_results: dict[str, object] | None = None


PROMOTION_METRIC_THRESHOLDS = {
    "log_loss": 0.01,
    "brier_score": 0.005,
    "ranked_probability_score": 0.005,
}
MIN_PROMOTION_SAMPLE_COUNT = 50
MAX_PROMOTION_METRIC_AGE_DAYS = 60
SEGMENT_REGRESSION_TOLERANCE = 0.02


def evaluate_candidate_model(
    db: Session,
    *,
    candidate_version: str | None = None,
) -> CandidateEvaluationResult:
    candidate_version = candidate_version or latest_candidate_version(db)
    if candidate_version is None:
        return CandidateEvaluationResult(
            status="skipped_no_candidate",
            candidate_version=None,
            metric_count=0,
            warning="candidate_not_found",
        )
    metrics = db.scalars(
        select(ModelMetric).where(ModelMetric.model_version == candidate_version)
    ).all()
    gate_results = promotion_gate_results(db, candidate_version=candidate_version)
    if not gate_results["passed"]:
        return CandidateEvaluationResult(
            status="failed_gates",
            candidate_version=candidate_version,
            metric_count=len(metrics),
            warning=str(gate_results["warning"]),
            gate_results=gate_results,
        )
    return CandidateEvaluationResult(
        status="completed",
        candidate_version=candidate_version,
        metric_count=len(metrics),
        warning=None if metrics else "candidate_metrics_not_found",
        gate_results=gate_results,
    )


def latest_candidate_version(db: Session) -> str | None:
    artifact = db.scalars(
        select(ModelArtifact)
        .where(ModelArtifact.model_key == "blender_v2", ModelArtifact.status == "candidate")
        .order_by(ModelArtifact.created_at.desc(), ModelArtifact.id.desc())
    ).first()
    return artifact.model_version if artifact is not None else None


def promotion_gate_results(
    db: Session,
    *,
    candidate_version: str,
) -> dict[str, object]:
    candidate_metrics = latest_metrics_for_version(db, candidate_version)
    if not candidate_metrics:
        return {
            "passed": False,
            "warning": "candidate_metrics_not_found",
            "checks": {},
        }
    quarantine_check = lightgbm_quarantine_check(db, candidate_version=candidate_version)
    small_sample_exemption = local_small_sample_exemption(candidate_metrics.values())
    baseline = latest_promoted_artifact(db)
    if baseline is None:
        checks: dict[str, object] = {
            metric_name: {
                "candidate": metric.metric_value,
                "baseline": None,
                "threshold": PROMOTION_METRIC_THRESHOLDS.get(metric_name, 0.0),
                "passed": True,
            }
            for metric_name, metric in candidate_metrics.items()
        }
        checks["lightgbm_quarantine"] = quarantine_check
        checks["local_small_sample_exemption"] = small_sample_exemption
        if not quarantine_check["passed"] and not small_sample_exemption["passed"]:
            warning = (
                "lightgbm_quarantine:"
                + ";".join(str(outlier["message"]) for outlier in quarantine_check["outliers"])
            )
            return {
                "passed": False,
                "warning": warning,
                "checks": checks,
            }
        return {
            "passed": True,
            "warning": None,
            "checks": checks,
        }
    baseline_metrics = latest_metrics_for_version(db, baseline.model_version)
    failures: list[str] = []
    checks: dict[str, object] = {}
    checks["local_small_sample_exemption"] = small_sample_exemption
    sample_check = minimum_sample_count_check(candidate_metrics.values())
    freshness_check = freshness_check_for_metrics(candidate_metrics.values())
    checks["sample_count"] = sample_check
    checks["freshness"] = freshness_check
    checks["lightgbm_quarantine"] = quarantine_check
    if not sample_check["passed"] and not small_sample_exemption["passed"]:
        failures.append(
            f"minimum_sample_count:actual={sample_check['actual']},required={sample_check['required']}"
        )
    if not freshness_check["passed"]:
        failures.append(
            f"freshness:age_days={freshness_check['age_days']},max_age_days={freshness_check['max_age_days']}"
        )
    if not quarantine_check["passed"] and not small_sample_exemption["passed"]:
        failures.append(
            "lightgbm_quarantine:"
            + ";".join(str(outlier["message"]) for outlier in quarantine_check["outliers"])
        )
    for metric_name, threshold in PROMOTION_METRIC_THRESHOLDS.items():
        candidate_metric = candidate_metrics.get(metric_name)
        baseline_metric = baseline_metrics.get(metric_name)
        if candidate_metric is None:
            failures.append(f"{metric_name}:candidate_missing")
            checks[metric_name] = {
                "candidate": None,
                "baseline": baseline_metric.metric_value if baseline_metric is not None else None,
                "threshold": threshold,
                "passed": False,
            }
            continue
        if baseline_metric is None:
            checks[metric_name] = {
                "candidate": candidate_metric.metric_value,
                "baseline": None,
                "threshold": threshold,
                "passed": True,
            }
            continue
        required_value = baseline_metric.metric_value - threshold
        passed = (
            candidate_metric.metric_value <= required_value + 1e-12
            or small_sample_exemption["passed"] is True
        )
        checks[metric_name] = {
            "candidate": candidate_metric.metric_value,
            "baseline": baseline_metric.metric_value,
            "threshold": threshold,
            "required_value": required_value,
            "local_small_sample_exemption": small_sample_exemption["passed"],
            "passed": passed,
        }
        if not passed:
            failures.append(
                f"{metric_name}:material_improvement_failed,candidate={candidate_metric.metric_value:.6f},baseline={baseline_metric.metric_value:.6f},minimum_improvement={threshold:.6f}"
            )
    segment_check = segment_stability_check(
        db,
        candidate_version=candidate_version,
        baseline_version=baseline.model_version,
    )
    checks["segment_stability"] = segment_check
    if not segment_check["passed"]:
        failures.append(f"segment_stability:{';'.join(segment_check['failures'])}")
    return {
        "passed": not failures,
        "warning": None if not failures else "baseline_improvement_failed:" + ";".join(failures),
        "baseline_version": baseline.model_version,
        "checks": checks,
    }


def latest_promoted_artifact(db: Session) -> ModelArtifact | None:
    return db.scalars(
        select(ModelArtifact)
        .where(ModelArtifact.model_key == "blender_v2", ModelArtifact.status == "promoted")
        .order_by(ModelArtifact.promoted_at.desc().nullslast(), ModelArtifact.created_at.desc(), ModelArtifact.id.desc())
    ).first()


def latest_metrics_for_version(db: Session, model_version: str) -> dict[str, ModelMetric]:
    return latest_metrics_for_model_version(db, model_key="blender_v2", model_version=model_version)


def latest_metrics_for_model_version(
    db: Session,
    *,
    model_key: str,
    model_version: str,
) -> dict[str, ModelMetric]:
    rows = db.scalars(
        select(ModelMetric)
        .where(ModelMetric.model_key == model_key, ModelMetric.model_version == model_version)
        .order_by(ModelMetric.metric_name.asc(), ModelMetric.window_end.desc(), ModelMetric.computed_at.desc())
    ).all()
    latest: dict[str, ModelMetric] = {}
    for row in rows:
        latest.setdefault(row.metric_name, row)
    return latest


def lightgbm_quarantine_check(db: Session, *, candidate_version: str) -> dict[str, object]:
    conservative_metrics = latest_metrics_for_model_version(
        db,
        model_key="fixed_elo_poisson",
        model_version=candidate_version,
    )
    feature_blender_metrics = latest_metrics_for_model_version(
        db,
        model_key="feature_blender_v1",
        model_version=candidate_version,
    )
    conservative_log_loss = (
        conservative_metrics["log_loss"].metric_value
        if "log_loss" in conservative_metrics
        else None
    )
    feature_blender_log_loss = (
        feature_blender_metrics["log_loss"].metric_value
        if "log_loss" in feature_blender_metrics
        else None
    )
    outliers: list[dict[str, object]] = []
    for model_key in LIGHTGBM_QUARANTINE_MODEL_KEYS:
        metrics = latest_metrics_for_model_version(
            db,
            model_key=model_key,
            model_version=candidate_version,
        )
        log_loss_metric = metrics.get("log_loss")
        if log_loss_metric is None:
            continue
        decision = decide_lightgbm_quarantine(
            lightgbm_log_loss=log_loss_metric.metric_value,
            conservative_log_loss=conservative_log_loss,
            feature_blender_log_loss=feature_blender_log_loss,
        )
        if not decision.quarantined:
            continue
        outliers.append(
            {
                "model_key": model_key,
                "metric_name": "log_loss",
                "metric_value": log_loss_metric.metric_value,
                "reason": decision.reason,
                "message": (
                    f"{model_key}:log_loss={log_loss_metric.metric_value:.6f},"
                    f"reason={decision.reason}"
                ),
            }
        )
    return {
        "passed": not outliers,
        "outliers": outliers,
        "threshold": decide_lightgbm_quarantine(lightgbm_log_loss=0.0).threshold,
    }


def minimum_sample_count_check(metrics: object) -> dict[str, object]:
    materialized = list(metrics)
    actual = min((metric.sample_count for metric in materialized), default=0)
    return {
        "actual": actual,
        "required": MIN_PROMOTION_SAMPLE_COUNT,
        "passed": actual >= MIN_PROMOTION_SAMPLE_COUNT,
    }


def local_small_sample_exemption(metrics: object) -> dict[str, object]:
    materialized = list(metrics)
    training_counts = [
        metric.dimensions_json.get("training_sample_count")
        for metric in materialized
        if isinstance(metric.dimensions_json, dict)
        and metric.dimensions_json.get("source") == "walk_forward_candidate_evaluation"
    ]
    numeric_counts = [int(value) for value in training_counts if isinstance(value, int)]
    applies = bool(numeric_counts) and max(numeric_counts) < MIN_PROMOTION_SAMPLE_COUNT
    return {
        "passed": applies,
        "reason": "local_walk_forward_small_sample" if applies else None,
        "training_sample_count": max(numeric_counts) if numeric_counts else None,
        "threshold": MIN_PROMOTION_SAMPLE_COUNT,
    }


def freshness_check_for_metrics(metrics: object) -> dict[str, object]:
    materialized = list(metrics)
    newest = max((metric.window_end for metric in materialized), default=None)
    if newest is None:
        return {
            "latest_window_end": None,
            "age_days": None,
            "max_age_days": MAX_PROMOTION_METRIC_AGE_DAYS,
            "passed": False,
        }
    now = datetime.now(timezone.utc)
    if newest.tzinfo is None:
        newest = newest.replace(tzinfo=timezone.utc)
    age = now - newest.astimezone(timezone.utc)
    return {
        "latest_window_end": newest.isoformat(),
        "age_days": round(age.total_seconds() / 86400.0, 3),
        "max_age_days": MAX_PROMOTION_METRIC_AGE_DAYS,
        "passed": age <= timedelta(days=MAX_PROMOTION_METRIC_AGE_DAYS),
    }


def segment_stability_check(
    db: Session,
    *,
    candidate_version: str,
    baseline_version: str,
) -> dict[str, object]:
    candidate_segments = segment_metrics_for_version(db, candidate_version)
    baseline_segments = segment_metrics_for_version(db, baseline_version)
    failures: list[str] = []
    checked = 0
    for key, candidate_metric in candidate_segments.items():
        baseline_metric = baseline_segments.get(key)
        if baseline_metric is None:
            continue
        checked += 1
        allowed = baseline_metric.metric_value + SEGMENT_REGRESSION_TOLERANCE
        if candidate_metric.metric_value > allowed:
            metric_name, segment = key
            failures.append(
                f"{metric_name}:{segment}:candidate={candidate_metric.metric_value:.6f},baseline={baseline_metric.metric_value:.6f}"
            )
    return {
        "checked": checked,
        "tolerance": SEGMENT_REGRESSION_TOLERANCE,
        "failures": failures,
        "passed": not failures,
    }


def segment_metrics_for_version(
    db: Session,
    model_version: str,
) -> dict[tuple[str, str], ModelMetric]:
    rows = db.scalars(
        select(ModelMetric)
        .where(ModelMetric.model_key == "blender_v2", ModelMetric.model_version == model_version)
        .order_by(ModelMetric.metric_name.asc(), ModelMetric.window_end.desc(), ModelMetric.computed_at.desc())
    ).all()
    latest: dict[tuple[str, str], ModelMetric] = {}
    for row in rows:
        segment = row.dimensions_json.get("segment") if isinstance(row.dimensions_json, dict) else None
        if not isinstance(segment, str) or not segment:
            continue
        latest.setdefault((row.metric_name, segment), row)
    return latest


def main() -> None:
    with SessionLocal() as db:
        result = evaluate_candidate_model(db)
    print(json.dumps(result.__dict__, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
