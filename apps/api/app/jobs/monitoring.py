from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.model import (
    calibration_drift_warnings,
    feature_distribution_drift,
    prediction_distribution_drift,
)
from app.domain.ids import stable_entity_id
from app.models import ModelAlert, ModelMetric
from app.schemas import ModelDriftMetric, ModelWarning


@dataclass(frozen=True)
class ModelMonitoringResult:
    status: str
    generated_at: datetime
    metric_count: int
    drift_alerts: int
    warning_codes: list[str]


def run_model_monitoring_checks(
    db: Session,
    *,
    generated_at: datetime | None = None,
) -> ModelMonitoringResult:
    generated_at = ensure_utc(generated_at or datetime.now(timezone.utc))
    stored_metrics = db.scalars(
        select(ModelMetric).order_by(
            ModelMetric.metric_name.asc(),
            ModelMetric.window_end.desc(),
            ModelMetric.computed_at.desc(),
        )
    ).all()
    warnings = calibration_drift_warnings(stored_metrics)
    prediction_rows, prediction_warnings = prediction_distribution_drift(db)
    feature_rows, feature_warnings = feature_distribution_drift(db)
    warnings.extend(prediction_warnings)
    warnings.extend(feature_warnings)

    persisted = persist_model_drift_alerts(
        db,
        warnings=warnings,
        drift_metrics=[*prediction_rows, *feature_rows],
        generated_at=generated_at,
    )
    db.commit()
    return ModelMonitoringResult(
        status="completed",
        generated_at=generated_at,
        metric_count=len(stored_metrics) + len(prediction_rows) + len(feature_rows),
        drift_alerts=persisted,
        warning_codes=[warning.code for warning in warnings],
    )


def persist_model_drift_alerts(
    db: Session,
    *,
    warnings: Iterable[ModelWarning],
    drift_metrics: Iterable[ModelDriftMetric],
    generated_at: datetime,
) -> int:
    metrics_by_name = {metric.metric_name: metric for metric in drift_metrics}
    persisted = 0
    for warning in warnings:
        if warning.severity == "info":
            continue
        metric_name = warning.metric_name or warning.code
        metric_value = warning.metric_value
        if metric_value is None:
            metric_value = metric_value_for_warning(warning, metrics_by_name)
        alert_id = stable_entity_id(
            "model_alert",
            "model_drift",
            warning.code,
            metric_name,
            readable=warning.code,
        )
        alert = db.get(ModelAlert, alert_id)
        if alert is None:
            alert = ModelAlert(id=alert_id)
            db.add(alert)
        alert.alert_type = "model_drift"
        alert.severity = warning.severity
        alert.message = warning.message
        alert.model_key = "blender_v2"
        alert.metric_name = metric_name
        alert.metric_value = metric_value
        alert.threshold = threshold_for_warning(warning.code)
        alert.created_at = generated_at
        alert.details_json = {
            "code": warning.code,
            "metric_name": metric_name,
            "persisted_by": "run_model_monitoring_checks",
        }
        persisted += 1
    return persisted


def metric_value_for_warning(
    warning: ModelWarning,
    metrics_by_name: dict[str, ModelDriftMetric],
) -> float | None:
    if warning.code == "prediction_distribution_drift":
        values = [
            metric.delta
            for metric_name, metric in metrics_by_name.items()
            if metric_name.startswith("prediction_")
        ]
        return max_finite(values)
    if warning.code == "feature_distribution_drift":
        values = [
            metric.delta
            for metric_name, metric in metrics_by_name.items()
            if metric_name.startswith("feature_")
        ]
        return max_finite(values)
    metric = metrics_by_name.get(warning.metric_name or warning.code)
    return metric.delta if metric is not None else None


def max_finite(values: Iterable[float | None]) -> float | None:
    finite_values = [
        float(value)
        for value in values
        if value is not None and isfinite(float(value))
    ]
    return max(finite_values) if finite_values else None


def threshold_for_warning(code: str) -> float | None:
    if code in {"prediction_distribution_drift", "feature_distribution_drift"}:
        return 0.20
    if code == "calibration_window_drift":
        return 0.05
    return None


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
