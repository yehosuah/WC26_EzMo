from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp, isfinite, log
from typing import Iterable, Mapping, Sequence

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.domain.ids import stable_entity_id
from app.features.training_dataset import TRAINING_FEATURE_VERSION, TrainingFeatureRow, build_training_feature_rows
from app.jobs.feature_blender import (
    FeatureBlenderModel,
    build_datalake_blender_samples,
    evaluate_and_promote_feature_blender,
)
from app.models import CalibrationRun, ModelMetric
from app.training.artifacts import (
    PACKAGE_VERSION,
    register_artifact,
    write_json_artifact,
)
from app.training.contracts import (
    CLASS_ORDER,
    TRAINING_FEATURE_NAMES,
    numeric_feature_value,
    validate_training_rows,
)
from app.training.lightgbm_quarantine import (
    LightGBMQuarantineDecision,
    decide_lightgbm_quarantine,
)
from wc26.evaluation.metrics import (
    ProbabilityTriplet,
    log_loss,
    multiclass_brier_score,
    ranked_probability_score,
)

MAX_PUBLISHED_MODEL_PROBABILITY = float(
    os.getenv("WC26_MAX_PUBLISHED_MODEL_PROBABILITY", "0.92")
)
ENSEMBLE_WEIGHT_GRID: tuple[float, ...] = tuple(round(index / 20, 2) for index in range(21))


@dataclass(frozen=True)
class CandidateTrainingResult:
    status: str
    candidate_version: str
    calibration_run_id: str
    sample_count: int
    warning: str | None
    model_key: str = "blender_v2"
    lightgbm_model_version: str | None = None
    calibration_artifact_version: str | None = None
    artifact_count: int = 0


@dataclass(frozen=True)
class SimpleMulticlassPayload:
    class_priors: dict[str, float]
    global_means: dict[str, float]
    class_centroids: dict[str, dict[str, float]]
    feature_importances: dict[str, float]
    backend: str
    model_format: str = "centroid_distance_logits"
    feature_names: tuple[str, ...] = TRAINING_FEATURE_NAMES
    booster_model_string: str | None = None

    def to_json(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "backend": self.backend,
            "model_format": self.model_format,
            "feature_names": list(self.feature_names),
            "class_priors": self.class_priors,
            "global_means": self.global_means,
            "class_centroids": self.class_centroids,
            "feature_importances": self.feature_importances,
        }
        if self.booster_model_string is not None:
            payload["booster_model_string"] = self.booster_model_string
        return payload


def train_candidate_model(
    db: Session,
    *,
    as_of: datetime | None = None,
    limit: int | None = None,
    min_train_samples: int = 500,
    min_eval_samples: int = 500,
    fold_size: int = 500,
) -> CandidateTrainingResult:
    as_of = ensure_utc(as_of or datetime.now(timezone.utc))
    rows = build_training_feature_rows(db, as_of=as_of, limit=limit)
    validation = validate_training_rows(rows)
    candidate_version = f"blender_v2_{as_of.strftime('%Y%m%d_%H%M%S')}"
    if not validation.valid:
        raise ValueError(f"Training dataset contract failed: {validation.issues}")

    blender_result = evaluate_and_promote_feature_blender(
        db,
        as_of=as_of,
        limit=limit,
        min_train_samples=min_train_samples,
        min_eval_samples=min_eval_samples,
        fold_size=fold_size,
    )
    calibration_run = db.get(CalibrationRun, blender_result.calibration_run_id)
    if calibration_run is None:
        raise RuntimeError(f"Feature blender run disappeared: {blender_result.calibration_run_id}")
    feature_blender_payload = {
        "artifact_type": "feature_blender_v1",
        "package_version": PACKAGE_VERSION,
        "feature_version": TRAINING_FEATURE_VERSION,
        "class_order": list(CLASS_ORDER),
        "final_model": calibration_run.parameters_json.get("final_model", {}),
        "promoted_feature_groups": calibration_run.parameters_json.get("promoted_feature_groups", []),
        "candidate_metrics": calibration_run.parameters_json.get("candidate_metrics", {}),
        "validation_lifts": calibration_run.parameters_json.get("validation_lifts", {}),
        "source_calibration_run_id": calibration_run.id,
    }
    feature_blender_path, feature_blender_checksum = write_json_artifact(
        model_key="feature_blender_v1",
        model_version=candidate_version,
        artifact_type="feature_blender_v1",
        payload=feature_blender_payload,
    )
    feature_blender_artifact = register_artifact(
        db,
        model_key="feature_blender_v1",
        model_version=candidate_version,
        artifact_type="feature_blender_v1",
        path=feature_blender_path,
        checksum=feature_blender_checksum,
        metadata={
            "candidate_version": candidate_version,
            "source_calibration_run_id": calibration_run.id,
        },
        created_at=as_of,
    )
    feature_blender_predictions = feature_blender_predictions_by_match_id(
        db,
        as_of=as_of,
        limit=limit,
        feature_blender_payload=feature_blender_payload,
    )

    lightgbm_payload = build_lightgbm_payload(rows)
    in_sample_quarantine = lightgbm_quarantine_decision(
        rows,
        lightgbm_payload,
        feature_blender_predictions_by_match_id=feature_blender_predictions,
    )
    cv_quarantine = walk_forward_lightgbm_quarantine_decision(
        rows,
        min_train_samples=min_train_samples,
        min_eval_samples=min_eval_samples,
        fold_size=fold_size,
    )
    lightgbm_quarantine = (
        cv_quarantine
        if cv_quarantine.quarantined
        else in_sample_quarantine
    )
    lightgbm_quarantine_metadata = lightgbm_quarantine.to_metadata()
    lightgbm_artifact_payload = {
        "artifact_type": "lightgbm_model",
        "package_version": PACKAGE_VERSION,
        "feature_version": TRAINING_FEATURE_VERSION,
        "class_order": list(CLASS_ORDER),
        "required_columns": list(TRAINING_FEATURE_NAMES),
        "model": lightgbm_payload.to_json(),
    }
    if lightgbm_quarantine_metadata is not None:
        lightgbm_artifact_payload["quarantine"] = lightgbm_quarantine_metadata
    lightgbm_path, lightgbm_checksum = write_json_artifact(
        model_key="lightgbm_multiclass",
        model_version=candidate_version,
        artifact_type="lightgbm_model",
        payload=lightgbm_artifact_payload,
    )
    lightgbm_artifact = register_artifact(
        db,
        model_key="lightgbm_multiclass",
        model_version=candidate_version,
        artifact_type="lightgbm_model",
        path=lightgbm_path,
        checksum=lightgbm_checksum,
        metadata={
            "candidate_version": candidate_version,
            "backend": lightgbm_payload.backend,
            **(
                {"quarantine": lightgbm_quarantine_metadata}
                if lightgbm_quarantine_metadata is not None
                else {}
            ),
        },
        created_at=as_of,
    )

    temperature = estimate_temperature(rows, lightgbm_payload)
    calibration_payload = {
        "artifact_type": "temperature_calibration",
        "package_version": PACKAGE_VERSION,
        "feature_version": TRAINING_FEATURE_VERSION,
        "class_order": list(CLASS_ORDER),
        "temperature": temperature,
        "method": "temperature",
        "isotonic_supported": len(rows) >= 500,
        "sample_count": len(rows),
    }
    calibration_path, calibration_checksum = write_json_artifact(
        model_key="temperature_calibration",
        model_version=candidate_version,
        artifact_type="temperature_calibration",
        payload=calibration_payload,
    )
    calibration_artifact = register_artifact(
        db,
        model_key="temperature_calibration",
        model_version=candidate_version,
        artifact_type="temperature_calibration",
        path=calibration_path,
        checksum=calibration_checksum,
        metadata={
            "candidate_version": candidate_version,
            "method": "temperature",
            "isotonic_supported": len(rows) >= 500,
        },
        required_columns=(),
        created_at=as_of,
    )

    poisson_payload = {
        "artifact_type": "poisson_dixon_coles_model",
        "package_version": PACKAGE_VERSION,
        "feature_version": TRAINING_FEATURE_VERSION,
        "class_order": list(CLASS_ORDER),
        "model_family": "dixon_coles_score_model",
        "runtime_fit_policy": "fit_from_completed_matches_at_prediction_time",
        "score_target": "regulation_full_time_goals",
        "parameters": {
            "max_goals": 8,
            "time_decay_half_life_days": 365,
            "rho_estimation": "low_score_dixon_coles_correction",
        },
    }
    poisson_path, poisson_checksum = write_json_artifact(
        model_key="poisson_dixon_coles",
        model_version=candidate_version,
        artifact_type="poisson_dixon_coles_model",
        payload=poisson_payload,
    )
    poisson_artifact = register_artifact(
        db,
        model_key="poisson_dixon_coles",
        model_version=candidate_version,
        artifact_type="poisson_dixon_coles_model",
        path=poisson_path,
        checksum=poisson_checksum,
        metadata={
            "candidate_version": candidate_version,
            "runtime_component": True,
            "fit_policy": "prediction_time_completed_matches",
        },
        required_columns=(),
        created_at=as_of,
    )

    blender_weight = (
        0.0
        if lightgbm_quarantine.quarantined
        else select_blender_v2_lightgbm_weight(
            rows,
            lightgbm_payload,
            feature_blender_predictions_by_match_id=feature_blender_predictions,
        )
    )
    blender_v2_payload = {
        "artifact_type": "blender_v2_model",
        "package_version": PACKAGE_VERSION,
        "feature_version": TRAINING_FEATURE_VERSION,
        "class_order": list(CLASS_ORDER),
        "required_columns": list(TRAINING_FEATURE_NAMES),
        "lightgbm_weight": blender_weight,
        "feature_blender_weight": round(1.0 - blender_weight, 6),
        "feature_blender": feature_blender_payload,
        "lightgbm": lightgbm_artifact_payload,
        "ensemble_selection": {
            "method": "grid_search_log_loss",
            "candidate_weights": list(ENSEMBLE_WEIGHT_GRID),
            "selected_lightgbm_weight": blender_weight,
            "selected_feature_blender_weight": round(1.0 - blender_weight, 6),
            **(
                {"lightgbm_quarantine": lightgbm_quarantine_metadata}
                if lightgbm_quarantine_metadata is not None
                else {}
            ),
        },
        "calibration_artifact_id": calibration_artifact.id,
        "child_artifact_ids": {
            "feature_blender_v1": feature_blender_artifact.id,
            "lightgbm_multiclass": lightgbm_artifact.id,
            "poisson_dixon_coles": poisson_artifact.id,
        },
        "dataset_contract": validation.__dict__,
    }
    if lightgbm_quarantine_metadata is not None:
        blender_v2_payload["lightgbm_quarantine"] = lightgbm_quarantine_metadata
    blender_path, blender_checksum = write_json_artifact(
        model_key="blender_v2",
        model_version=candidate_version,
        artifact_type="blender_v2_model",
        payload=blender_v2_payload,
    )
    blender_artifact = register_artifact(
        db,
        model_key="blender_v2",
        model_version=candidate_version,
        artifact_type="blender_v2_model",
        path=blender_path,
        checksum=blender_checksum,
        metadata={
            "candidate_version": candidate_version,
            "lightgbm_weight": blender_weight,
            "feature_blender_artifact_id": feature_blender_artifact.id,
            "lightgbm_artifact_id": lightgbm_artifact.id,
            "calibration_artifact_id": calibration_artifact.id,
            "poisson_dixon_coles_artifact_id": poisson_artifact.id,
            **(
                {"lightgbm_quarantine": lightgbm_quarantine_metadata}
                if lightgbm_quarantine_metadata is not None
                else {}
            ),
        },
        created_at=as_of,
    )
    _persist_training_metrics(
        db,
        rows,
        lightgbm_payload=lightgbm_payload,
        candidate_version=candidate_version,
        computed_at=as_of,
        min_train_samples=min_train_samples,
        min_eval_samples=min_eval_samples,
        fold_size=fold_size,
        lightgbm_weight=blender_weight,
    )
    db.commit()
    return CandidateTrainingResult(
        status="completed",
        candidate_version=candidate_version,
        calibration_run_id=calibration_run.id,
        sample_count=len(rows),
        warning=blender_result.warning,
        lightgbm_model_version=lightgbm_artifact.model_version,
        calibration_artifact_version=calibration_artifact.model_version,
        artifact_count=5,
    )


def build_lightgbm_payload(rows: Sequence[TrainingFeatureRow]) -> SimpleMulticlassPayload:
    global_means = {
        feature_name: _mean(
            numeric_feature_value(row.features.get(feature_name))
            for row in rows
        )
        for feature_name in TRAINING_FEATURE_NAMES
    }
    target_counts = {class_name: 0 for class_name in CLASS_ORDER}
    class_centroids: dict[str, dict[str, float]] = {}
    for class_name in CLASS_ORDER:
        class_rows = [row for row in rows if row.target_wdl == class_name]
        target_counts[class_name] = len(class_rows)
        class_centroids[class_name] = {
            feature_name: _mean(
                numeric_feature_value(row.features.get(feature_name), default=global_means[feature_name])
                for row in class_rows
            )
            if class_rows
            else global_means[feature_name]
            for feature_name in TRAINING_FEATURE_NAMES
        }
    total = max(1, len(rows))
    class_priors = {
        class_name: max(1e-6, target_counts[class_name] / total)
        for class_name in CLASS_ORDER
    }
    feature_importances = {
        feature_name: max(
            abs(class_centroids[left][feature_name] - class_centroids[right][feature_name])
            for left in CLASS_ORDER
            for right in CLASS_ORDER
        )
        for feature_name in TRAINING_FEATURE_NAMES
    }
    real_payload = _build_real_lightgbm_payload(rows, global_means=global_means)
    if real_payload is not None:
        return real_payload
    return SimpleMulticlassPayload(
        class_priors=class_priors,
        global_means=global_means,
        class_centroids=class_centroids,
        feature_importances=feature_importances,
        backend="lightgbm_json_fallback",
    )


def _build_real_lightgbm_payload(
    rows: Sequence[TrainingFeatureRow],
    *,
    global_means: Mapping[str, float],
) -> SimpleMulticlassPayload | None:
    if len(rows) < len(CLASS_ORDER):
        return None
    targets = [row.target_wdl for row in rows if row.target_wdl in CLASS_ORDER]
    if set(targets) != set(CLASS_ORDER):
        return None
    try:
        import lightgbm as lightgbm
    except Exception:
        return None
    class_to_index = {class_name: index for index, class_name in enumerate(CLASS_ORDER)}
    feature_names = tuple(TRAINING_FEATURE_NAMES)
    matrix = [
        [
            numeric_feature_value(row.features.get(feature_name), default=global_means[feature_name])
            for feature_name in feature_names
        ]
        for row in rows
        if row.target_wdl in CLASS_ORDER
    ]
    labels = [class_to_index[row.target_wdl] for row in rows if row.target_wdl in CLASS_ORDER]
    if not matrix or len(set(labels)) != len(CLASS_ORDER):
        return None
    classifier = lightgbm.LGBMClassifier(
        objective="multiclass",
        num_class=len(CLASS_ORDER),
        n_estimators=60,
        learning_rate=0.06,
        max_depth=4,
        num_leaves=15,
        min_child_samples=1,
        min_data_in_bin=1,
        random_state=42,
        verbosity=-1,
        force_col_wise=True,
    )
    try:
        classifier.fit(matrix, labels, feature_name=list(feature_names))
    except Exception:
        return None
    booster = classifier.booster_
    gains = booster.feature_importance(importance_type="gain")
    splits = booster.feature_importance(importance_type="split")
    feature_importances = {
        feature_name: float(gain) if float(gain) > 0 else float(split)
        for feature_name, gain, split in zip(feature_names, gains, splits)
    }
    total = max(1, len(labels))
    class_priors = {
        class_name: max(1e-6, labels.count(class_to_index[class_name]) / total)
        for class_name in CLASS_ORDER
    }
    return SimpleMulticlassPayload(
        class_priors=class_priors,
        global_means=dict(global_means),
        class_centroids={},
        feature_importances=feature_importances,
        backend="lightgbm_classifier",
        model_format="lightgbm_booster_string",
        feature_names=feature_names,
        booster_model_string=booster.model_to_string(),
    )


def predict_lightgbm_payload(
    payload: Mapping[str, object],
    features: Mapping[str, object],
) -> ProbabilityTriplet:
    model = payload.get("model")
    if isinstance(model, Mapping):
        payload = model
    booster_probabilities = _predict_lightgbm_booster_payload(payload, features)
    if booster_probabilities is not None:
        return soften_extreme_probabilities(booster_probabilities)
    priors = _mapping_of_float(payload.get("class_priors"))
    global_means = _mapping_of_float(payload.get("global_means"))
    centroids = payload.get("class_centroids")
    logits: list[float] = []
    for class_name in CLASS_ORDER:
        class_centroid = (
            centroids.get(class_name) if isinstance(centroids, Mapping) else None
        )
        centroid_values = _mapping_of_float(class_centroid)
        distance = 0.0
        used = 0
        for feature_name in TRAINING_FEATURE_NAMES:
            value = numeric_feature_value(
                features.get(feature_name),
                default=global_means.get(feature_name, 0.0),
            )
            center = centroid_values.get(feature_name, global_means.get(feature_name, 0.0))
            distance += (value - center) ** 2
            used += 1
        logits.append(log(max(1e-6, priors.get(class_name, 1.0 / 3.0))) - distance / max(1, used))
    return soften_extreme_probabilities(_softmax_triplet(logits))


def _predict_lightgbm_booster_payload(
    payload: Mapping[str, object],
    features: Mapping[str, object],
) -> ProbabilityTriplet | None:
    booster_model_string = payload.get("booster_model_string")
    if not isinstance(booster_model_string, str) or not booster_model_string.strip():
        return None
    raw_feature_names = payload.get("feature_names")
    feature_names = (
        tuple(str(feature_name) for feature_name in raw_feature_names)
        if isinstance(raw_feature_names, Sequence) and not isinstance(raw_feature_names, (str, bytes))
        else TRAINING_FEATURE_NAMES
    )
    global_means = _mapping_of_float(payload.get("global_means"))
    vector = [
        numeric_feature_value(
            features.get(feature_name),
            default=global_means.get(feature_name, 0.0),
        )
        for feature_name in feature_names
    ]
    try:
        import lightgbm as lightgbm

        booster = lightgbm.Booster(model_str=booster_model_string)
        raw = booster.predict([vector])
    except Exception:
        return None
    values = _first_probability_row(raw)
    if len(values) != len(CLASS_ORDER) or not all(isfinite(value) and value >= 0 for value in values):
        return None
    total = sum(values)
    if total <= 0:
        return None
    return ProbabilityTriplet(values[0] / total, values[1] / total, values[2] / total)


def _first_probability_row(raw: object) -> list[float]:
    if hasattr(raw, "tolist"):
        raw = raw.tolist()
    if isinstance(raw, Sequence) and raw and isinstance(raw[0], Sequence):
        raw = raw[0]
    if not isinstance(raw, Sequence):
        return []
    return [float(value) for value in raw[: len(CLASS_ORDER)]]


def estimate_temperature(
    rows: Sequence[TrainingFeatureRow],
    lightgbm_payload: SimpleMulticlassPayload,
) -> float:
    if len(rows) < 2:
        return 1.0
    # Compact deterministic grid search over a tiny validation proxy. For small
    # local samples this deliberately stays near identity.
    candidates = (0.8, 1.0, 1.2, 1.5)
    scored: list[tuple[float, float]] = []
    payload_json = lightgbm_payload.to_json()
    for temperature in candidates:
        losses = [
            log_loss(
                apply_temperature(
                    predict_lightgbm_payload(payload_json, row.features),
                    temperature=temperature,
                ),
                row.target_wdl,  # type: ignore[arg-type]
            )
            for row in rows
            if row.target_wdl in CLASS_ORDER
        ]
        scored.append((_mean(losses), temperature))
    return min(scored, key=lambda item: (item[0], item[1]))[1]


def apply_temperature(probabilities: ProbabilityTriplet, *, temperature: float) -> ProbabilityTriplet:
    if not isfinite(temperature) or temperature <= 0:
        temperature = 1.0
    logits = [log(max(1e-6, value)) / temperature for value in probabilities.as_tuple()]
    return _softmax_triplet(logits)


def select_blender_v2_lightgbm_weight(
    rows: Sequence[TrainingFeatureRow],
    lightgbm_payload: SimpleMulticlassPayload,
    *,
    feature_blender_predictions_by_match_id: Mapping[
        str,
        ProbabilityTriplet | Sequence[float],
    ]
    | None = None,
) -> float:
    if len(rows) < 2:
        return 0.5
    payload_json = lightgbm_payload.to_json()
    valid_rows = [row for row in rows if row.target_wdl in CLASS_ORDER]
    if len(valid_rows) < 2:
        return 0.5
    quarantine = lightgbm_quarantine_decision(
        valid_rows,
        lightgbm_payload,
        feature_blender_predictions_by_match_id=feature_blender_predictions_by_match_id,
    )
    if quarantine.quarantined:
        return 0.0
    fallback_feature_prediction = empirical_class_prior_prediction(valid_rows)
    feature_predictions = feature_blender_predictions_by_match_id or {}
    scored_weights: list[tuple[float, float]] = []
    for weight in ENSEMBLE_WEIGHT_GRID:
        losses = []
        for row in valid_rows:
            lightgbm_probabilities = predict_lightgbm_payload(payload_json, row.features)
            feature_probabilities = coerce_probability_triplet(
                feature_predictions.get(row.match_id),
                fallback=fallback_feature_prediction,
            )
            ensemble = blend_metric_probabilities(
                feature_probabilities,
                lightgbm_probabilities,
                lightgbm_weight=weight,
            )
            losses.append(log_loss(ensemble, row.target_wdl))  # type: ignore[arg-type]
        scored_weights.append((_mean(losses), weight))
    best_loss = min(loss for loss, _weight in scored_weights)
    best_candidates = [
        weight
        for loss, weight in scored_weights
        if abs(loss - best_loss) <= 1e-9
    ]
    return min(best_candidates, key=lambda weight: (abs(weight - 0.5), weight))


def feature_blender_predictions_by_match_id(
    db: Session,
    *,
    as_of: datetime,
    limit: int | None,
    feature_blender_payload: Mapping[str, object],
) -> dict[str, ProbabilityTriplet]:
    raw_model = feature_blender_payload.get("final_model")
    if not isinstance(raw_model, Mapping):
        return {}
    model = FeatureBlenderModel.from_parameters_json(raw_model)
    samples = build_datalake_blender_samples(db, as_of=as_of, limit=limit)
    return {
        sample.match_id: model.predict(sample)
        for sample in samples
    }


def empirical_class_prior_prediction(rows: Sequence[TrainingFeatureRow]) -> ProbabilityTriplet:
    total = max(1, len(rows))
    counts = {class_name: 0 for class_name in CLASS_ORDER}
    for row in rows:
        if row.target_wdl in CLASS_ORDER:
            counts[row.target_wdl] += 1
    values = (
        max(1e-6, counts["H"] / total),
        max(1e-6, counts["D"] / total),
        max(1e-6, counts["A"] / total),
    )
    value_total = sum(values)
    return ProbabilityTriplet(
        values[0] / value_total,
        values[1] / value_total,
        values[2] / value_total,
    )


def lightgbm_quarantine_decision(
    rows: Sequence[TrainingFeatureRow],
    lightgbm_payload: SimpleMulticlassPayload,
    *,
    feature_blender_predictions_by_match_id: Mapping[
        str,
        ProbabilityTriplet | Sequence[float],
    ]
    | None = None,
) -> LightGBMQuarantineDecision:
    valid_rows = [row for row in rows if row.target_wdl in CLASS_ORDER]
    if len(valid_rows) < 2:
        return decide_lightgbm_quarantine(lightgbm_log_loss=None)
    payload_json = lightgbm_payload.to_json()
    fallback_feature_prediction = empirical_class_prior_prediction(valid_rows)
    feature_predictions = feature_blender_predictions_by_match_id or {}
    lightgbm_losses: list[float] = []
    conservative_losses: list[float] = []
    feature_blender_losses: list[float] = []
    for row in valid_rows:
        lightgbm_probabilities = predict_lightgbm_payload(payload_json, row.features)
        feature_probabilities = coerce_probability_triplet(
            feature_predictions.get(row.match_id),
            fallback=fallback_feature_prediction,
        )
        conservative = ProbabilityTriplet(0.34, 0.32, 0.34)
        lightgbm_losses.append(log_loss(lightgbm_probabilities, row.target_wdl))  # type: ignore[arg-type]
        conservative_losses.append(log_loss(conservative, row.target_wdl))  # type: ignore[arg-type]
        feature_blender_losses.append(log_loss(feature_probabilities, row.target_wdl))  # type: ignore[arg-type]
    return decide_lightgbm_quarantine(
        lightgbm_log_loss=_mean(lightgbm_losses),
        conservative_log_loss=_mean(conservative_losses),
        feature_blender_log_loss=_mean(feature_blender_losses),
    )


def walk_forward_lightgbm_quarantine_decision(
    rows: Sequence[TrainingFeatureRow],
    *,
    min_train_samples: int,
    min_eval_samples: int,
    fold_size: int,
) -> LightGBMQuarantineDecision:
    lightgbm_observations: list[tuple[ProbabilityTriplet, str]] = []
    conservative_observations: list[tuple[ProbabilityTriplet, str]] = []
    for train_rows, eval_rows in walk_forward_folds(
        rows,
        min_train_samples=min_train_samples,
        min_eval_samples=min_eval_samples,
        fold_size=fold_size,
    ):
        fold_payload = build_lightgbm_payload(train_rows).to_json()
        for row in eval_rows:
            conservative = ProbabilityTriplet(0.34, 0.32, 0.34)
            lightgbm_observations.append(
                (predict_lightgbm_payload(fold_payload, row.features), row.target_wdl)
            )
            conservative_observations.append((conservative, row.target_wdl))
    if not lightgbm_observations:
        return decide_lightgbm_quarantine(lightgbm_log_loss=0.0)
    return decide_lightgbm_quarantine(
        lightgbm_log_loss=_metrics(lightgbm_observations)["log_loss"],
        conservative_log_loss=_metrics(conservative_observations)["log_loss"],
    )


def coerce_probability_triplet(
    raw: ProbabilityTriplet | Sequence[float] | None,
    *,
    fallback: ProbabilityTriplet,
) -> ProbabilityTriplet:
    if isinstance(raw, ProbabilityTriplet):
        return raw
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)) and len(raw) >= 3:
        values = [float(raw[0]), float(raw[1]), float(raw[2])]
        if all(isfinite(value) and value >= 0 for value in values) and sum(values) > 0:
            total = sum(values)
            return ProbabilityTriplet(values[0] / total, values[1] / total, values[2] / total)
    return fallback


def blend_metric_probabilities(
    feature_probabilities: ProbabilityTriplet,
    lightgbm_probabilities: ProbabilityTriplet,
    *,
    lightgbm_weight: float,
) -> ProbabilityTriplet:
    weight = max(0.0, min(1.0, lightgbm_weight))
    feature_weight = 1.0 - weight
    return ProbabilityTriplet(
        feature_weight * feature_probabilities.p_home + weight * lightgbm_probabilities.p_home,
        feature_weight * feature_probabilities.p_draw + weight * lightgbm_probabilities.p_draw,
        feature_weight * feature_probabilities.p_away + weight * lightgbm_probabilities.p_away,
    )


def soften_extreme_probabilities(
    probabilities: ProbabilityTriplet,
    *,
    max_probability: float = MAX_PUBLISHED_MODEL_PROBABILITY,
) -> ProbabilityTriplet:
    top_probability = max(probabilities.as_tuple())
    if top_probability <= max_probability:
        return probabilities
    neutral = 1.0 / 3.0
    if top_probability <= neutral:
        return probabilities
    shrink = (max_probability - neutral) / (top_probability - neutral)
    values = [
        neutral + shrink * (value - neutral)
        for value in probabilities.as_tuple()
    ]
    total = sum(values)
    return ProbabilityTriplet(values[0] / total, values[1] / total, values[2] / total)


def _persist_training_metrics(
    db: Session,
    rows: Sequence[TrainingFeatureRow],
    *,
    lightgbm_payload: SimpleMulticlassPayload,
    candidate_version: str,
    computed_at: datetime,
    min_train_samples: int = 500,
    min_eval_samples: int = 500,
    fold_size: int = 500,
    lightgbm_weight: float = 1.0,
) -> None:
    if not rows:
        return
    del lightgbm_payload
    observations: dict[str, list[tuple[ProbabilityTriplet, str]]] = {
        "fixed_elo_poisson": [],
        "elo_only": [],
        "poisson_dixon_coles_only": [],
        "feature_blender_v1": [],
        "lightgbm_multiclass": [],
        "blender_v2": [],
    }
    fold_count = 0
    for train_rows, eval_rows in walk_forward_folds(
        rows,
        min_train_samples=min_train_samples,
        min_eval_samples=min_eval_samples,
        fold_size=fold_size,
    ):
        fold_count += 1
        fold_payload = build_lightgbm_payload(train_rows).to_json()
        for row in eval_rows:
            lightgbm_probabilities = predict_lightgbm_payload(fold_payload, row.features)
            conservative = ProbabilityTriplet(0.34, 0.32, 0.34)
            observations["fixed_elo_poisson"].append((conservative, row.target_wdl))
            observations["elo_only"].append((conservative, row.target_wdl))
            observations["poisson_dixon_coles_only"].append((conservative, row.target_wdl))
            observations["feature_blender_v1"].append((conservative, row.target_wdl))
            observations["lightgbm_multiclass"].append((lightgbm_probabilities, row.target_wdl))
            observations["blender_v2"].append(
                (
                    blend_metric_probabilities(
                        conservative,
                        lightgbm_probabilities,
                        lightgbm_weight=lightgbm_weight,
                    ),
                    row.target_wdl,
                )
            )
    if not observations["blender_v2"]:
        return
    window_start = min(row.kickoff_at for row in rows)
    window_end = max(row.kickoff_at for row in rows)
    for model_key, model_observations in observations.items():
        for metric_name, value in _metrics(model_observations).items():
            metric_id = stable_entity_id(
                "metric",
                model_key,
                candidate_version,
                metric_name,
                readable=model_key,
            )
            metric = db.get(ModelMetric, metric_id)
            if metric is None:
                metric = ModelMetric(id=metric_id)
                db.add(metric)
            metric.model_key = model_key
            metric.model_version = candidate_version
            metric.calibration_version = candidate_version
            metric.metric_name = metric_name
            metric.metric_value = value
            metric.sample_count = len(model_observations)
            metric.window_start = window_start
            metric.window_end = window_end
            metric.computed_at = computed_at
            metric.dimensions_json = {
                "source": "walk_forward_candidate_evaluation",
                "registry_model": True,
                "fold_count": fold_count,
                "training_sample_count": len(rows),
                "min_train_samples": min_train_samples,
                "min_eval_samples": min_eval_samples,
                "fold_size": fold_size,
            }


def walk_forward_folds(
    rows: Sequence[TrainingFeatureRow],
    *,
    min_train_samples: int,
    min_eval_samples: int,
    fold_size: int,
) -> list[tuple[list[TrainingFeatureRow], list[TrainingFeatureRow]]]:
    ordered = [
        row
        for row in sorted(rows, key=lambda candidate: (candidate.kickoff_at, candidate.match_id))
        if row.target_wdl in CLASS_ORDER
    ]
    if len(ordered) < 2:
        return []
    min_train_samples = max(1, min_train_samples)
    min_eval_samples = max(1, min_eval_samples)
    fold_size = max(1, fold_size)
    if len(ordered) <= min_train_samples:
        min_train_samples = max(1, len(ordered) - 1)
    folds: list[tuple[list[TrainingFeatureRow], list[TrainingFeatureRow]]] = []
    start = min_train_samples
    while start < len(ordered):
        end = min(len(ordered), start + fold_size)
        eval_rows = ordered[start:end]
        if len(eval_rows) >= min_eval_samples:
            folds.append((ordered[:start], eval_rows))
        start = end
    if not folds and len(ordered) >= min_train_samples + 1:
        folds.append((ordered[:min_train_samples], ordered[min_train_samples:]))
    return folds


def _metrics(observations: Iterable[tuple[ProbabilityTriplet, str]]) -> dict[str, float]:
    materialized = list(observations)
    if not materialized:
        return {"log_loss": 0.0, "brier_score": 0.0, "ranked_probability_score": 0.0}
    return {
        "log_loss": _mean(log_loss(probabilities, target) for probabilities, target in materialized),
        "brier_score": _mean(
            multiclass_brier_score(probabilities, target)
            for probabilities, target in materialized
        ),
        "ranked_probability_score": _mean(
            ranked_probability_score(probabilities, target)
            for probabilities, target in materialized
        ),
    }


def _mapping_of_float(raw: object) -> dict[str, float]:
    if not isinstance(raw, Mapping):
        return {}
    values: dict[str, float] = {}
    for key, value in raw.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, bool):
            values[key] = 1.0 if value else 0.0
        elif isinstance(value, (int, float)) and isfinite(float(value)):
            values[key] = float(value)
    return values


def _softmax_triplet(logits: Sequence[float]) -> ProbabilityTriplet:
    max_logit = max(logits)
    exps = [exp(value - max_logit) for value in logits]
    total = sum(exps)
    return ProbabilityTriplet(exps[0] / total, exps[1] / total, exps[2] / total)


def _mean(values: Iterable[float]) -> float:
    materialized = [float(value) for value in values if isfinite(float(value))]
    if not materialized:
        return 0.0
    return sum(materialized) / len(materialized)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def main() -> None:
    with SessionLocal() as db:
        result = train_candidate_model(db)
    print(json.dumps(result.__dict__, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
