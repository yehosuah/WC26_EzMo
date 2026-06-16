from __future__ import annotations

import os
from math import exp, isfinite, log
from typing import Mapping, Sequence

from app.features.training_dataset import TRAINING_FEATURE_NAMES
from app.training.contracts import CLASS_ORDER, numeric_feature_value
from wc26.evaluation.metrics import ProbabilityTriplet

MAX_PUBLISHED_MODEL_PROBABILITY = float(
    os.getenv("WC26_MAX_PUBLISHED_MODEL_PROBABILITY", "0.92")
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


def apply_temperature(probabilities: ProbabilityTriplet, *, temperature: float) -> ProbabilityTriplet:
    if not isfinite(temperature) or temperature <= 0:
        temperature = 1.0
    logits = [log(max(1e-6, value)) / temperature for value in probabilities.as_tuple()]
    return _softmax_triplet(logits)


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
