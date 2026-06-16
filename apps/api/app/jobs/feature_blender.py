from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp, isfinite, log
from typing import Iterable, Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.features.training_dataset import (
    TRAINING_FEATURE_VERSION,
    TrainingFeatureRow,
    build_training_feature_rows,
)
from app.models import CalibrationRun, Match, ModelMetric
from app.predictions.elo import EloModel
from app.predictions.poisson import PoissonScoreModel, TeamGoalStats
from app.predictions.probabilities import WdlProbabilities
from app.predictions.service import (
    ELO_WEIGHT,
    POISSON_WEIGHT,
    blend_probabilities_fixed,
)
from wc26.evaluation.metrics import (
    CLASSES,
    OutcomeClass,
    ProbabilityTriplet,
    log_loss,
    multiclass_brier_score,
    normalize_probability_triplet as normalize_metric_triplet,
    ranked_probability_score,
)

FEATURE_BLENDER_VERSION = "feature_blender_walk_forward_v0"
FIXED_BLEND_KEY = "fixed_blend"
LEARNED_CALIBRATOR_KEY = "learned_calibrator"

DEFAULT_FEATURE_GROUPS: dict[str, tuple[str, ...]] = {
    "rating": (
        "elo_rating_diff",
        "home_rating_uncertainty",
        "away_rating_uncertainty",
    ),
    "recent_team_stats": (
        "recent_xg_for_diff",
        "recent_xg_against_diff",
        "recent_shots_for_diff",
        "recent_set_piece_xg_diff",
        "recent_pressing_proxy_diff",
    ),
    "standings": (
        "standings_points_per_match_diff",
        "standings_goal_diff_per_match_diff",
    ),
    "rest_venue": (
        "rest_days_diff",
        "is_neutral_site",
        "venue_type_host_country_neutral",
        "home_venue_country_match",
        "away_venue_country_match",
    ),
    "lineup_quality": (
        "xi_value_diff",
        "attack_value_vs_defense_diff",
        "midfield_value_diff",
        "gk_value_diff",
        "lineup_certainty_diff",
    ),
    "chemistry": (
        "lineup_chemistry_diff",
        "central_spine_continuity_diff",
        "defensive_chemistry_diff",
        "midfield_chemistry_diff",
        "attacking_chemistry_diff",
        "formation_stability_diff",
    ),
    "matchup": (
        "zone_matchup_diff",
        "style_matchup_diff",
        "chemistry_matchup_diff",
        "set_piece_matchup",
        "transition_matchup",
    ),
}


@dataclass(frozen=True)
class BlenderSample:
    match_id: str
    kickoff_at: datetime
    target_wdl: OutcomeClass
    baseline_probabilities: WdlProbabilities
    features: dict[str, float | None]
    feature_version: str

    @classmethod
    def from_training_row(
        cls,
        row: TrainingFeatureRow,
        *,
        baseline_probabilities: WdlProbabilities,
    ) -> "BlenderSample":
        features = _numeric_features_without_target(row.features)
        _add_diff_feature(
            features,
            "recent_xg_for_diff",
            "home_recent_xg_for",
            "away_recent_xg_for",
        )
        _add_diff_feature(
            features,
            "recent_xg_against_diff",
            "home_recent_xg_against",
            "away_recent_xg_against",
        )
        _add_diff_feature(
            features,
            "recent_shots_for_diff",
            "home_recent_shots_for",
            "away_recent_shots_for",
        )
        _add_diff_feature(
            features,
            "recent_set_piece_xg_diff",
            "home_recent_set_piece_xg",
            "away_recent_set_piece_xg",
        )
        _add_diff_feature(
            features,
            "recent_pressing_proxy_diff",
            "home_recent_pressing_proxy",
            "away_recent_pressing_proxy",
        )
        _add_diff_feature(
            features,
            "standings_goal_diff_per_match_diff",
            "home_standings_goal_diff_per_match",
            "away_standings_goal_diff_per_match",
        )
        return cls(
            match_id=row.match_id,
            kickoff_at=row.kickoff_at,
            target_wdl=_valid_target(row.target_wdl),
            baseline_probabilities=baseline_probabilities,
            features=features,
            feature_version=row.feature_version,
        )


@dataclass(frozen=True)
class FeatureBlenderModel:
    feature_names: tuple[str, ...]
    means: dict[str, float]
    scales: dict[str, float]
    biases: tuple[float, float, float]
    coefficients: dict[str, tuple[float, float, float]]

    @classmethod
    def fit(
        cls,
        samples: Sequence[BlenderSample],
        *,
        feature_names: Sequence[str],
        epochs: int = 100,
        learning_rate: float = 0.08,
        l2_penalty: float = 0.001,
    ) -> "FeatureBlenderModel":
        feature_tuple = tuple(feature_names)
        means, scales = _feature_normalization(samples, feature_tuple)
        biases = [0.0, 0.0, 0.0]
        coefficients = {
            feature_name: [0.0, 0.0, 0.0] for feature_name in feature_tuple
        }
        if not samples:
            return cls(
                feature_names=feature_tuple,
                means=means,
                scales=scales,
                biases=(0.0, 0.0, 0.0),
                coefficients={},
            )

        for _ in range(max(1, epochs)):
            bias_gradient = [0.0, 0.0, 0.0]
            coefficient_gradient = {
                feature_name: [0.0, 0.0, 0.0] for feature_name in feature_tuple
            }
            for sample in samples:
                values = _normalized_values(sample, feature_tuple, means, scales)
                probabilities = _predict_with_parameters(
                    sample.baseline_probabilities,
                    biases=biases,
                    coefficients=coefficients,
                    feature_values=values,
                )
                for class_index, class_name in enumerate(CLASSES):
                    observed = 1.0 if sample.target_wdl == class_name else 0.0
                    error = probabilities.as_tuple()[class_index] - observed
                    bias_gradient[class_index] += error
                    for feature_name in feature_tuple:
                        coefficient_gradient[feature_name][class_index] += (
                            error * values[feature_name]
                        )
            sample_count = float(len(samples))
            for class_index in range(len(CLASSES)):
                biases[class_index] -= learning_rate * (
                    bias_gradient[class_index] / sample_count
                )
            for feature_name in feature_tuple:
                for class_index in range(len(CLASSES)):
                    gradient = (
                        coefficient_gradient[feature_name][class_index] / sample_count
                        + l2_penalty * coefficients[feature_name][class_index]
                    )
                    coefficients[feature_name][class_index] -= learning_rate * gradient
            _center_parameters(biases, coefficients)

        return cls(
            feature_names=feature_tuple,
            means=means,
            scales=scales,
            biases=(biases[0], biases[1], biases[2]),
            coefficients={
                feature_name: (
                    values[0],
                    values[1],
                    values[2],
                )
                for feature_name, values in coefficients.items()
            },
        )

    def predict(self, sample: BlenderSample) -> ProbabilityTriplet:
        values = _normalized_values(sample, self.feature_names, self.means, self.scales)
        return _predict_with_parameters(
            sample.baseline_probabilities,
            biases=list(self.biases),
            coefficients={
                feature_name: list(class_coefficients)
                for feature_name, class_coefficients in self.coefficients.items()
            },
            feature_values=values,
        )

    def to_parameters_json(self) -> dict[str, object]:
        return {
            "feature_names": list(self.feature_names),
            "means": self.means,
            "scales": self.scales,
            "class_biases": list(self.biases),
            "coefficients": {
                feature_name: list(values)
                for feature_name, values in self.coefficients.items()
            },
        }

    @classmethod
    def from_parameters_json(cls, payload: Mapping[str, object]) -> "FeatureBlenderModel":
        raw_feature_names = payload.get("feature_names")
        feature_names = (
            tuple(str(feature_name) for feature_name in raw_feature_names)
            if isinstance(raw_feature_names, Sequence)
            and not isinstance(raw_feature_names, (str, bytes))
            else ()
        )
        raw_biases = payload.get("class_biases")
        biases = (
            tuple(float(value) for value in raw_biases[:3])  # type: ignore[index]
            if isinstance(raw_biases, Sequence)
            and not isinstance(raw_biases, (str, bytes))
            and len(raw_biases) >= 3
            else (0.0, 0.0, 0.0)
        )
        raw_coefficients = payload.get("coefficients")
        coefficients: dict[str, tuple[float, float, float]] = {}
        if isinstance(raw_coefficients, Mapping):
            for feature_name, values in raw_coefficients.items():
                if not isinstance(feature_name, str):
                    continue
                if (
                    isinstance(values, Sequence)
                    and not isinstance(values, (str, bytes))
                    and len(values) >= 3
                ):
                    coefficients[feature_name] = (
                        float(values[0]),
                        float(values[1]),
                        float(values[2]),
                    )
        return cls(
            feature_names=feature_names,
            means=_float_mapping(payload.get("means")),
            scales=_float_mapping(payload.get("scales")),
            biases=(biases[0], biases[1], biases[2]),
            coefficients=coefficients,
        )


@dataclass(frozen=True)
class ModelEvaluationMetrics:
    model_key: str
    log_loss: float
    brier_score: float
    ranked_probability_score: float
    sample_count: int

    def to_json(self) -> dict[str, object]:
        return {
            "model_key": self.model_key,
            "log_loss": self.log_loss,
            "brier_score": self.brier_score,
            "ranked_probability_score": self.ranked_probability_score,
            "sample_count": self.sample_count,
        }


@dataclass(frozen=True)
class FeatureSelectionResult:
    sample_count: int
    evaluation_sample_count: int
    promoted_feature_groups: tuple[str, ...]
    metrics_by_model: dict[str, ModelEvaluationMetrics]
    final_model: FeatureBlenderModel
    warning: str | None = None


@dataclass(frozen=True)
class FeaturePromotionResult:
    calibration_run_id: str
    calibration_version: str
    sample_count: int
    evaluation_sample_count: int
    promoted_feature_groups: tuple[str, ...]
    warning: str | None


def evaluate_and_promote_feature_blender(
    db: Session,
    *,
    as_of: datetime | None = None,
    limit: int | None = None,
    min_train_samples: int = 500,
    min_eval_samples: int = 500,
    fold_size: int = 500,
    min_log_loss_improvement: float = 0.002,
    feature_groups: Mapping[str, Sequence[str]] | None = None,
) -> FeaturePromotionResult:
    as_of = _ensure_utc(as_of or datetime.now(timezone.utc))
    groups = feature_groups or DEFAULT_FEATURE_GROUPS
    samples = build_datalake_blender_samples(db, as_of=as_of, limit=limit)
    selection = select_feature_groups_walk_forward(
        samples,
        feature_groups=groups,
        min_train_samples=min_train_samples,
        min_eval_samples=min_eval_samples,
        fold_size=fold_size,
        min_log_loss_improvement=min_log_loss_improvement,
    )
    calibration_version = f"blend_eval_{as_of.strftime('%Y%m%d_%H%M%S')}"
    calibration_run_id = stable_entity_id(
        "calibration",
        FEATURE_BLENDER_VERSION,
        calibration_version,
        str(min_train_samples),
        str(fold_size),
        readable=calibration_version,
    )
    calibration_run = CalibrationRun(
        id=calibration_run_id,
        calibration_version=calibration_version,
        started_at=as_of,
        completed_at=as_of,
        status="completed",
        window_size=limit or len(samples),
        min_samples=min_train_samples,
        sample_count=selection.sample_count,
        warning=selection.warning,
        parameters_json=_artifact_parameters(
            selection,
            as_of=as_of,
            min_train_samples=min_train_samples,
            min_eval_samples=min_eval_samples,
            fold_size=fold_size,
            min_log_loss_improvement=min_log_loss_improvement,
            feature_groups=groups,
        ),
    )
    db.merge(calibration_run)
    _persist_model_metrics(
        db,
        selection.metrics_by_model.values(),
        calibration_version=calibration_version,
        samples=samples,
        min_train_samples=min_train_samples,
        promoted_feature_groups=selection.promoted_feature_groups,
    )
    db.commit()
    return FeaturePromotionResult(
        calibration_run_id=calibration_run_id,
        calibration_version=calibration_version,
        sample_count=selection.sample_count,
        evaluation_sample_count=selection.evaluation_sample_count,
        promoted_feature_groups=selection.promoted_feature_groups,
        warning=selection.warning,
    )


def select_feature_groups_walk_forward(
    samples: Sequence[BlenderSample],
    *,
    feature_groups: Mapping[str, Sequence[str]],
    min_train_samples: int = 500,
    min_eval_samples: int = 500,
    fold_size: int = 500,
    min_log_loss_improvement: float = 0.002,
) -> FeatureSelectionResult:
    ordered_samples = tuple(
        sorted(samples, key=lambda sample: (sample.kickoff_at, sample.match_id))
    )
    if min_train_samples < 1:
        raise ValueError("min_train_samples must be positive")
    if min_eval_samples < 1:
        raise ValueError("min_eval_samples must be positive")
    if fold_size < 1:
        raise ValueError("fold_size must be positive")

    baseline = _baseline_metrics(ordered_samples, min_train_samples=min_train_samples)
    metrics_by_model: dict[str, ModelEvaluationMetrics] = {
        baseline.model_key: baseline,
    }
    if baseline.sample_count < min_eval_samples:
        final_model = FeatureBlenderModel.fit(ordered_samples, feature_names=())
        return FeatureSelectionResult(
            sample_count=len(ordered_samples),
            evaluation_sample_count=baseline.sample_count,
            promoted_feature_groups=(),
            metrics_by_model=metrics_by_model,
            final_model=final_model,
            warning="insufficient_walk_forward_evaluation_samples",
        )

    calibrator = _walk_forward_metrics(
        ordered_samples,
        model_key=LEARNED_CALIBRATOR_KEY,
        feature_names=(),
        min_train_samples=min_train_samples,
        fold_size=fold_size,
    )
    metrics_by_model[calibrator.model_key] = calibrator

    promoted_groups: list[str] = []
    incumbent_loss = min(baseline.log_loss, calibrator.log_loss)
    remaining_groups = list(feature_groups)
    while remaining_groups:
        evaluated_candidates: list[tuple[str, ModelEvaluationMetrics]] = []
        for group_name in remaining_groups:
            candidate_groups = tuple(promoted_groups + [group_name])
            feature_names = _feature_names_for_groups(feature_groups, candidate_groups)
            model_key = _learned_blender_key(candidate_groups)
            metric = _walk_forward_metrics(
                ordered_samples,
                model_key=model_key,
                feature_names=feature_names,
                min_train_samples=min_train_samples,
                fold_size=fold_size,
            )
            metrics_by_model[metric.model_key] = metric
            evaluated_candidates.append((group_name, metric))
        best_group, best_metric = min(
            evaluated_candidates,
            key=lambda item: (item[1].log_loss, item[0]),
        )
        if best_metric.log_loss < incumbent_loss - min_log_loss_improvement:
            promoted_groups.append(best_group)
            remaining_groups.remove(best_group)
            incumbent_loss = best_metric.log_loss
            continue
        break

    final_feature_names = _feature_names_for_groups(feature_groups, promoted_groups)
    final_model = FeatureBlenderModel.fit(
        ordered_samples,
        feature_names=final_feature_names,
    )
    return FeatureSelectionResult(
        sample_count=len(ordered_samples),
        evaluation_sample_count=baseline.sample_count,
        promoted_feature_groups=tuple(promoted_groups),
        metrics_by_model=metrics_by_model,
        final_model=final_model,
    )


def build_datalake_blender_samples(
    db: Session,
    *,
    as_of: datetime,
    limit: int | None,
) -> list[BlenderSample]:
    rows = build_training_feature_rows(db, as_of=as_of, limit=limit)
    rows_by_match_id = {row.match_id: row for row in rows}
    if not rows_by_match_id:
        return []
    all_matches = db.scalars(
        select(Match)
        .where(
            Match.target_wdl.in_(("H", "D", "A")),
            Match.kickoff_at < as_of,
        )
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()
    elo_model = EloModel()
    poisson_model = PoissonScoreModel()
    total_goals = 0
    total_team_matches = 0
    samples: list[BlenderSample] = []
    for match in all_matches:
        if match.target_wdl not in {"H", "D", "A"}:
            continue
        row = rows_by_match_id.get(match.id)
        if row is not None:
            elo_probabilities = elo_model.predict(
                home_team_id=match.home_team_id,
                away_team_id=match.away_team_id,
                is_neutral_site=match.is_neutral_site,
            )
            poisson_probabilities, _diagnostics = poisson_model.predict(
                home_team_id=match.home_team_id,
                away_team_id=match.away_team_id,
                is_neutral_site=match.is_neutral_site,
            )
            baseline_probabilities = blend_probabilities_fixed(
                elo_probabilities,
                poisson_probabilities,
            )
            samples.append(
                BlenderSample.from_training_row(
                    row,
                    baseline_probabilities=baseline_probabilities,
                )
            )
        elo_model.update_from_result(
            home_team_id=match.home_team_id,
            away_team_id=match.away_team_id,
            target_wdl=match.target_wdl,
            is_neutral_site=match.is_neutral_site,
        )
        total_goals, total_team_matches = _update_poisson_model(
            poisson_model,
            match,
            total_goals=total_goals,
            total_team_matches=total_team_matches,
        )
    return samples


def _update_poisson_model(
    poisson_model: PoissonScoreModel,
    match: Match,
    *,
    total_goals: int,
    total_team_matches: int,
) -> tuple[int, int]:
    if match.home_score_ft is None or match.away_score_ft is None:
        return total_goals, total_team_matches
    home_stats = poisson_model.team_stats.setdefault(match.home_team_id, TeamGoalStats())
    away_stats = poisson_model.team_stats.setdefault(match.away_team_id, TeamGoalStats())
    home_stats.goals_for += match.home_score_ft
    home_stats.goals_against += match.away_score_ft
    home_stats.matches += 1
    away_stats.goals_for += match.away_score_ft
    away_stats.goals_against += match.home_score_ft
    away_stats.matches += 1
    total_goals += match.home_score_ft + match.away_score_ft
    total_team_matches += 2
    poisson_model.global_goal_rate = total_goals / total_team_matches
    return total_goals, total_team_matches


def _baseline_metrics(
    samples: Sequence[BlenderSample],
    *,
    min_train_samples: int,
) -> ModelEvaluationMetrics:
    evaluated_samples = samples[min_train_samples:]
    return _metrics_from_predictions(
        FIXED_BLEND_KEY,
        (
            (
                ProbabilityTriplet(
                    sample.baseline_probabilities.p_home,
                    sample.baseline_probabilities.p_draw,
                    sample.baseline_probabilities.p_away,
                ),
                sample.target_wdl,
            )
            for sample in evaluated_samples
        ),
    )


def _walk_forward_metrics(
    samples: Sequence[BlenderSample],
    *,
    model_key: str,
    feature_names: Sequence[str],
    min_train_samples: int,
    fold_size: int,
) -> ModelEvaluationMetrics:
    predictions: list[tuple[ProbabilityTriplet, OutcomeClass]] = []
    sample_count = len(samples)
    for fold_start in range(min_train_samples, sample_count, fold_size):
        fold_end = min(sample_count, fold_start + fold_size)
        model = FeatureBlenderModel.fit(
            samples[:fold_start],
            feature_names=feature_names,
        )
        for sample in samples[fold_start:fold_end]:
            predictions.append((model.predict(sample), sample.target_wdl))
    return _metrics_from_predictions(model_key, predictions)


def _metrics_from_predictions(
    model_key: str,
    predictions: Iterable[tuple[ProbabilityTriplet, OutcomeClass]],
) -> ModelEvaluationMetrics:
    materialized = list(predictions)
    if not materialized:
        return ModelEvaluationMetrics(
            model_key=model_key,
            log_loss=0.0,
            brier_score=0.0,
            ranked_probability_score=0.0,
            sample_count=0,
        )
    return ModelEvaluationMetrics(
        model_key=model_key,
        log_loss=sum(log_loss(probabilities, target) for probabilities, target in materialized)
        / len(materialized),
        brier_score=sum(
            multiclass_brier_score(probabilities, target)
            for probabilities, target in materialized
        )
        / len(materialized),
        ranked_probability_score=sum(
            ranked_probability_score(probabilities, target)
            for probabilities, target in materialized
        )
        / len(materialized),
        sample_count=len(materialized),
    )


def _artifact_parameters(
    selection: FeatureSelectionResult,
    *,
    as_of: datetime,
    min_train_samples: int,
    min_eval_samples: int,
    fold_size: int,
    min_log_loss_improvement: float,
    feature_groups: Mapping[str, Sequence[str]],
) -> dict[str, object]:
    return {
        "artifact_type": "feature_blender_evaluation",
        "model_version": FEATURE_BLENDER_VERSION,
        "feature_version": TRAINING_FEATURE_VERSION,
        "baseline_model": f"fixed_blend_{int(ELO_WEIGHT * 100)}_{int(POISSON_WEIGHT * 100)}",
        "as_of": as_of.isoformat(),
        "min_train_samples": min_train_samples,
        "min_eval_samples": min_eval_samples,
        "fold_size": fold_size,
        "min_log_loss_improvement": min_log_loss_improvement,
        "feature_groups": {
            group_name: list(feature_names)
            for group_name, feature_names in feature_groups.items()
        },
        "promoted_feature_groups": list(selection.promoted_feature_groups),
        "candidate_metrics": {
            model_key: metrics.to_json()
            for model_key, metrics in sorted(selection.metrics_by_model.items())
        },
        "validation_lifts": _validation_lifts(selection.metrics_by_model),
        "final_model": selection.final_model.to_parameters_json(),
        "leakage_guard": (
            "walk-forward folds train only on matches before the evaluated fold"
        ),
    }


def _validation_lifts(
    metrics_by_model: Mapping[str, ModelEvaluationMetrics],
) -> dict[str, dict[str, float | int | str]]:
    baseline = metrics_by_model.get(FIXED_BLEND_KEY)
    if baseline is None:
        return {}
    return {
        model_key: {
            "status": "measured",
            "baseline_log_loss": round(baseline.log_loss, 6),
            "candidate_log_loss": round(metrics.log_loss, 6),
            "log_loss_lift": round(baseline.log_loss - metrics.log_loss, 6),
            "sample_count": metrics.sample_count,
        }
        for model_key, metrics in sorted(metrics_by_model.items())
    }


def _persist_model_metrics(
    db: Session,
    metrics: Iterable[ModelEvaluationMetrics],
    *,
    calibration_version: str,
    samples: Sequence[BlenderSample],
    min_train_samples: int,
    promoted_feature_groups: Sequence[str],
) -> None:
    if not samples:
        return
    window_start_index = min(min_train_samples, len(samples) - 1)
    window_start = samples[window_start_index].kickoff_at
    window_end = samples[-1].kickoff_at
    promoted_set = set(promoted_feature_groups)
    for metric in metrics:
        for metric_name in ("log_loss", "brier_score", "ranked_probability_score"):
            metric_id = stable_entity_id(
                "metric",
                metric.model_key,
                calibration_version,
                metric_name,
                window_start.isoformat(),
                window_end.isoformat(),
                readable=metric.model_key,
            )
            row = db.get(ModelMetric, metric_id)
            if row is None:
                row = ModelMetric(id=metric_id)
                db.add(row)
            row.model_key = metric.model_key
            row.model_version = FEATURE_BLENDER_VERSION
            row.calibration_version = calibration_version
            row.metric_name = metric_name
            row.metric_value = float(getattr(metric, metric_name))
            row.sample_count = metric.sample_count
            row.window_start = window_start
            row.window_end = window_end
            row.computed_at = _ensure_utc(datetime.now(timezone.utc))
            row.dimensions_json = {
                "source": "feature_blender_walk_forward",
                "promoted": _metric_groups(metric.model_key).issubset(promoted_set),
                "feature_groups": sorted(_metric_groups(metric.model_key)),
            }


def _metric_groups(model_key: str) -> set[str]:
    if not model_key.startswith("learned_blender:"):
        return set()
    return set(model_key.split(":", 1)[1].split("+"))


def _feature_names_for_groups(
    feature_groups: Mapping[str, Sequence[str]],
    selected_groups: Sequence[str],
) -> tuple[str, ...]:
    names: list[str] = []
    seen: set[str] = set()
    for group_name in selected_groups:
        for feature_name in feature_groups[group_name]:
            if feature_name not in seen:
                names.append(feature_name)
                seen.add(feature_name)
    return tuple(names)


def _learned_blender_key(groups: Sequence[str]) -> str:
    return "learned_blender:" + "+".join(groups)


def _feature_normalization(
    samples: Sequence[BlenderSample],
    feature_names: Sequence[str],
) -> tuple[dict[str, float], dict[str, float]]:
    means: dict[str, float] = {}
    scales: dict[str, float] = {}
    for feature_name in feature_names:
        values = [
            float(sample.features[feature_name])
            for sample in samples
            if _finite_feature(sample.features.get(feature_name))
        ]
        if not values:
            means[feature_name] = 0.0
            scales[feature_name] = 1.0
            continue
        mean = sum(values) / len(values)
        variance = sum((value - mean) ** 2 for value in values) / len(values)
        scale = variance**0.5
        means[feature_name] = mean
        scales[feature_name] = scale if scale > 1e-9 else 1.0
    return means, scales


def _float_mapping(raw: object) -> dict[str, float]:
    if not isinstance(raw, Mapping):
        return {}
    values: dict[str, float] = {}
    for key, value in raw.items():
        if isinstance(key, str) and isinstance(value, (int, float)) and isfinite(float(value)):
            values[key] = float(value)
    return values


def _normalized_values(
    sample: BlenderSample,
    feature_names: Sequence[str],
    means: Mapping[str, float],
    scales: Mapping[str, float],
) -> dict[str, float]:
    values: dict[str, float] = {}
    for feature_name in feature_names:
        value = sample.features.get(feature_name)
        if not _finite_feature(value):
            values[feature_name] = 0.0
        else:
            values[feature_name] = (
                float(value) - means.get(feature_name, 0.0)
            ) / scales.get(feature_name, 1.0)
    return values


def _predict_with_parameters(
    baseline_probabilities: WdlProbabilities,
    *,
    biases: Sequence[float],
    coefficients: Mapping[str, Sequence[float]],
    feature_values: Mapping[str, float],
) -> ProbabilityTriplet:
    epsilon = 1e-6
    logits = [
        log(max(epsilon, probability)) + biases[class_index]
        for class_index, probability in enumerate(baseline_probabilities.as_tuple())
    ]
    for feature_name, value in feature_values.items():
        class_coefficients = coefficients.get(feature_name, (0.0, 0.0, 0.0))
        for class_index in range(len(CLASSES)):
            logits[class_index] += class_coefficients[class_index] * value
    max_logit = max(logits)
    exps = [exp(logit - max_logit) for logit in logits]
    return normalize_metric_triplet(exps[0], exps[1], exps[2])


def _center_parameters(
    biases: list[float],
    coefficients: Mapping[str, list[float]],
) -> None:
    bias_mean = sum(biases) / len(biases)
    for index in range(len(biases)):
        biases[index] -= bias_mean
    for values in coefficients.values():
        coefficient_mean = sum(values) / len(values)
        for index in range(len(values)):
            values[index] -= coefficient_mean


def _numeric_features_without_target(
    features: Mapping[str, object],
) -> dict[str, float | None]:
    numeric: dict[str, float | None] = {}
    for key, value in features.items():
        if key == "target_wdl":
            continue
        if value is None:
            numeric[key] = None
        elif isinstance(value, bool):
            numeric[key] = 1.0 if value else 0.0
        elif isinstance(value, (int, float)) and isfinite(float(value)):
            numeric[key] = float(value)
    return numeric


def _add_diff_feature(
    features: dict[str, float | None],
    diff_name: str,
    left_name: str,
    right_name: str,
) -> None:
    left = features.get(left_name)
    right = features.get(right_name)
    features[diff_name] = (
        float(left) - float(right)
        if _finite_feature(left) and _finite_feature(right)
        else None
    )


def _finite_feature(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(float(value))
    )


def _valid_target(value: str) -> OutcomeClass:
    if value not in CLASSES:
        raise ValueError(f"Unsupported target: {value}")
    return value  # type: ignore[return-value]


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
