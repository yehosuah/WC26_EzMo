from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from math import isfinite
from typing import Iterable

from app.features.training_dataset import (
    TRAINING_FEATURE_NAMES,
    TRAINING_FEATURE_VERSION,
    TrainingFeatureRow,
)

CLASS_ORDER = ("H", "D", "A")
TRAINING_DATASET_CONTRACT_VERSION = "training_dataset_contract_v1"
MISSING_VALUE_POLICY = "numeric_missing_values_are_preserved_as_null_with_flags"
LEAKAGE_RULE = "feature inputs must have as_of_date strictly before prediction_time_utc"
REQUIRED_SOURCE_FLAGS = (
    "team_ratings",
    "team_match_stats",
    "standings",
    "lineup_features",
    "chemistry_matchup",
    "external_consensus",
    "leakage_guard",
    "source_coverage",
)


@dataclass(frozen=True)
class TrainingFeatureSchema:
    contract_version: str
    feature_version: str
    feature_names: tuple[str, ...]
    class_order: tuple[str, str, str]
    target_encoding: dict[str, str]
    missing_value_policy: str
    leakage_rule: str
    required_source_flags: tuple[str, ...]


@dataclass(frozen=True)
class TrainingRowsValidationReport:
    valid: bool
    row_count: int
    feature_version: str
    target_counts: dict[str, int]
    missing_value_policy: str
    leakage_rule: str
    required_source_flags: tuple[str, ...]
    issues: list[str]


def training_feature_schema() -> TrainingFeatureSchema:
    return TrainingFeatureSchema(
        contract_version=TRAINING_DATASET_CONTRACT_VERSION,
        feature_version=TRAINING_FEATURE_VERSION,
        feature_names=TRAINING_FEATURE_NAMES,
        class_order=CLASS_ORDER,
        target_encoding={
            "H": "home_score_ft > away_score_ft",
            "D": "home_score_ft == away_score_ft",
            "A": "home_score_ft < away_score_ft",
        },
        missing_value_policy=MISSING_VALUE_POLICY,
        leakage_rule=LEAKAGE_RULE,
        required_source_flags=REQUIRED_SOURCE_FLAGS,
    )


def validate_training_rows(
    rows: Iterable[TrainingFeatureRow],
) -> TrainingRowsValidationReport:
    materialized = list(rows)
    schema = training_feature_schema()
    issues: list[str] = []
    target_counter: Counter[str] = Counter()
    for index, row in enumerate(materialized):
        if row.feature_version != schema.feature_version:
            issues.append(f"row {index} feature_version mismatch: {row.feature_version}")
        if tuple(row.features.keys()) != schema.feature_names:
            issues.append(f"row {index} feature schema mismatch")
        if row.target_wdl not in CLASS_ORDER:
            issues.append(f"row {index} target_wdl must be one of H/D/A")
        else:
            target_counter[row.target_wdl] += 1
        if "target_wdl" in row.features:
            issues.append(f"row {index} leakage: target_wdl present in features")
        if row.prediction_time_utc > row.kickoff_at:
            issues.append(f"row {index} leakage: prediction_time_utc after kickoff")
        missing_sources = [
            source_key
            for source_key in schema.required_source_flags
            if source_key not in row.sources
        ]
        if missing_sources:
            issues.append(f"row {index} missing source flags: {','.join(missing_sources)}")
        for feature_name, value in row.features.items():
            if value is None:
                continue
            if isinstance(value, bool):
                continue
            if isinstance(value, (int, float)) and not isfinite(float(value)):
                issues.append(f"row {index} feature {feature_name} is not finite")
            elif not isinstance(value, (int, float, bool)):
                issues.append(f"row {index} feature {feature_name} is not numeric/bool/null")
    return TrainingRowsValidationReport(
        valid=not issues,
        row_count=len(materialized),
        feature_version=schema.feature_version,
        target_counts={class_name: target_counter[class_name] for class_name in CLASS_ORDER},
        missing_value_policy=schema.missing_value_policy,
        leakage_rule=schema.leakage_rule,
        required_source_flags=schema.required_source_flags,
        issues=issues,
    )


def feature_vector(row: TrainingFeatureRow) -> list[float | None]:
    return [row.features.get(feature_name) for feature_name in TRAINING_FEATURE_NAMES]


def numeric_feature_value(value: object, *, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)) and isfinite(float(value)):
        return float(value)
    return default
