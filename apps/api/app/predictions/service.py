from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp, isfinite, log
from typing import Iterable, Mapping, Sequence

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.features.chemistry_matchup import (
    STAGE5_FEATURE_VERSION,
    Stage5MatchFeatureData,
    build_stage5_match_features,
)
from app.features.lineups import MatchLineupSnapshotData, build_match_lineup_snapshot
from app.features.training_dataset import (
    TRAINING_FEATURE_VERSION,
    build_prediction_feature_row,
)
from app.models import (
    CalibrationRun,
    ExternalConsensusSnapshot,
    Match,
    MatchPrediction,
    PredictionComponent,
    PredictionRun,
)
from app.models import LineupFeatureSnapshot, MatchFeatureSnapshot
from app.predictions.elo import EloModel
from app.predictions.poisson import PoissonScoreModel
from app.predictions.probabilities import (
    WdlProbabilities,
    confidence_for,
    entropy_for,
    normalize_probability_triplet,
    predicted_class_for,
)
from app.training.artifacts import load_active_artifact
from app.training.inference import apply_temperature as apply_metric_temperature
from app.training.inference import predict_lightgbm_payload
from wc26.evaluation.metrics import ProbabilityTriplet

MODEL_VERSION = "wdl_snapshot_v0"
FEATURE_VERSION = STAGE5_FEATURE_VERSION
CALIBRATION_VERSION = "uncalibrated_v0"
PREDICTION_TYPE = "pre_match"
ELO_WEIGHT = 0.45
POISSON_WEIGHT = 0.55
FEATURE_BLENDER_ARTIFACT = "feature_blender_evaluation"
DRAW_CLOSE_MATCH_MARGIN = 0.18
DRAW_CLOSE_MATCH_MAX_LOGIT_LIFT = 0.38
DEFAULT_SNAPSHOT_FLUSH_BATCH_SIZE = 10
TOURNAMENT_CONTEXT_MAX_HOME_LOGIT_LIFT = 0.35
TOURNAMENT_CONTEXT_MAX_DRAW_LOGIT_LIFT = 0.12


@dataclass(frozen=True)
class LearnedFeatureBlendModel:
    feature_names: tuple[str, ...]
    means: dict[str, float]
    scales: dict[str, float]
    class_biases: tuple[float, float, float]
    coefficients: dict[str, tuple[float, float, float]]
    promoted_feature_groups: tuple[str, ...] = ()
    feature_version: str | None = None


@dataclass(frozen=True)
class ActiveCalibration:
    calibration_version: str
    biases: tuple[float, float, float] = (0.0, 0.0, 0.0)
    feature_blend_model: LearnedFeatureBlendModel | None = None
    promoted_feature_groups: tuple[str, ...] = ()
    is_trained: bool = False

    def apply(
        self,
        probabilities: WdlProbabilities,
        *,
        feature_values: Mapping[str, object] | None = None,
    ) -> WdlProbabilities:
        if not self.is_trained:
            return probabilities
        if self.feature_blend_model is not None:
            return _apply_feature_blend(
                probabilities,
                model=self.feature_blend_model,
                feature_values=feature_values,
            )
        epsilon = 1e-6
        logits = [
            log(max(epsilon, probability)) + bias
            for probability, bias in zip(probabilities.as_tuple(), self.biases)
        ]
        max_logit = max(logits)
        exps = [exp(logit - max_logit) for logit in logits]
        return normalize_probability_triplet(exps[0], exps[1], exps[2])


@dataclass(frozen=True)
class ActivePredictionArtifact:
    model_version: str
    payload: dict[str, object] | None
    status: str
    fallback_reason: str | None
    calibration_version: str
    calibration_payload: dict[str, object] | None
    calibration_status: str

    @property
    def is_loaded(self) -> bool:
        return self.payload is not None and self.status in {"loaded", "loaded_previous"}


def publication_calibration_version(
    *,
    active_calibration: ActiveCalibration,
    active_artifact: ActivePredictionArtifact,
) -> str:
    if active_calibration.is_trained:
        return active_calibration.calibration_version
    if active_artifact.calibration_payload is not None:
        return active_artifact.calibration_version
    return active_calibration.calibration_version


def publication_calibration_is_trained(
    *,
    active_calibration: ActiveCalibration,
    active_artifact: ActivePredictionArtifact,
) -> bool:
    return active_calibration.is_trained or active_artifact.calibration_payload is not None


def publication_calibration_artifact_type(
    *,
    active_calibration: ActiveCalibration,
    active_artifact: ActivePredictionArtifact,
) -> str:
    if active_calibration.is_trained:
        return (
            FEATURE_BLENDER_ARTIFACT
            if active_calibration.feature_blend_model is not None
            else "rolling_bias"
        )
    if active_artifact.calibration_payload is not None:
        return "temperature_calibration"
    return "legacy_bias"


def run_prediction_snapshots(
    db: Session,
    *,
    predicted_at: datetime | None = None,
    run_kind: str = "live",
    flush_batch_size: int | None = DEFAULT_SNAPSHOT_FLUSH_BATCH_SIZE,
) -> PredictionRun:
    predicted_at = ensure_utc(predicted_at or datetime.now(timezone.utc))
    if flush_batch_size is not None and flush_batch_size < 1:
        raise ValueError("flush_batch_size must be at least 1 when provided.")
    active_artifact = load_active_prediction_artifact(db, predicted_at=predicted_at)
    active_calibration = load_active_calibration(db, predicted_at=predicted_at)
    run_model_version = active_artifact.model_version if active_artifact.is_loaded else MODEL_VERSION
    run_calibration_version = publication_calibration_version(
        active_calibration=active_calibration,
        active_artifact=active_artifact,
    )
    run = PredictionRun(
        id=stable_entity_id(
            "run",
            run_model_version,
            FEATURE_VERSION,
            predicted_at.isoformat(),
            run_kind,
            readable="stage5",
        ),
        model_version=run_model_version,
        feature_version=FEATURE_VERSION,
        calibration_version=run_calibration_version,
        run_kind=run_kind,
        started_at=predicted_at,
        completed_at=None,
        status="running",
        metadata_json={},
    )
    db.add(run)
    db.flush()
    run_id = run.id

    completed_matches = list(load_completed_matches(db, predicted_at=predicted_at))
    upcoming_match_ids = load_upcoming_match_ids(db, predicted_at=predicted_at)

    elo_model = EloModel()
    for match in completed_matches:
        if match.target_wdl is None:
            continue
        elo_model.update_from_result(
            home_team_id=match.home_team_id,
            away_team_id=match.away_team_id,
            target_wdl=match.target_wdl,
            is_neutral_site=match.is_neutral_site,
        )

    poisson_model = PoissonScoreModel()
    poisson_model.fit(completed_matches)
    completed_match_count = len(completed_matches)
    db.expunge_all()
    run = _reload_prediction_run(db, run_id)

    matches_predicted = 0
    for index, match_id in enumerate(upcoming_match_ids, start=1):
        match = db.get(Match, match_id)
        if match is None:
            continue
        feature_values = _load_prediction_features(
            db,
            match=match,
            predicted_at=predicted_at,
        )
        store_match_prediction(
            db,
            run=run,
            match=match,
            elo_model=elo_model,
            poisson_model=poisson_model,
            predicted_at=predicted_at,
            feature_values=feature_values,
            active_calibration=active_calibration,
            active_artifact=active_artifact,
            model_version=run_model_version,
            calibration_version=run_calibration_version,
            prediction_type="historical_backtest" if run_kind == "backtest" else PREDICTION_TYPE,
        )
        matches_predicted += 1
        if flush_batch_size is not None and index % flush_batch_size == 0:
            db.flush()
            db.expunge_all()
            run = _reload_prediction_run(db, run_id)

    omitted_current_predictions_superseded = 0
    if run_kind == "live":
        omitted_current_predictions_superseded = supersede_current_predictions_outside_live_scope(
            db,
            live_match_ids=upcoming_match_ids,
            prediction_type=PREDICTION_TYPE,
        )

    run.status = "completed"
    run.completed_at = predicted_at
    run.metadata_json = {
        "completed_matches_used": completed_match_count,
        "matches_predicted": matches_predicted,
        "omitted_current_predictions_superseded": omitted_current_predictions_superseded,
        "blend_weights": {
            "elo": ELO_WEIGHT,
            "poisson_score_model": POISSON_WEIGHT,
        },
        "draw_adjustment": {
            "policy": "close_match_draw_logit_lift",
            "margin": DRAW_CLOSE_MATCH_MARGIN,
            "max_logit_lift": DRAW_CLOSE_MATCH_MAX_LOGIT_LIFT,
        },
        "calibration": {
            "version": run_calibration_version,
            "is_trained": publication_calibration_is_trained(
                active_calibration=active_calibration,
                active_artifact=active_artifact,
            ),
            "biases": list(active_calibration.biases),
            "promoted_feature_groups": list(active_calibration.promoted_feature_groups),
            "artifact_type": publication_calibration_artifact_type(
                active_calibration=active_calibration,
                active_artifact=active_artifact,
            ),
            "artifact_status": active_artifact.calibration_status,
        },
        "artifact": {
            "model_key": "blender_v2",
            "model_version": active_artifact.model_version,
            "status": active_artifact.status,
            "fallback_reason": active_artifact.fallback_reason,
        },
        "run_kind": run_kind,
    }
    db.commit()
    db.refresh(run)
    return run


def load_completed_matches(db: Session, *, predicted_at: datetime) -> Iterable[Match]:
    return db.scalars(
        select(Match)
        .where(Match.target_wdl.is_not(None), Match.kickoff_at < predicted_at)
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()


def load_upcoming_matches(db: Session, *, predicted_at: datetime) -> Iterable[Match]:
    return db.scalars(
        select(Match)
        .where(Match.status == "scheduled", Match.kickoff_at > predicted_at)
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()


def load_upcoming_match_ids(db: Session, *, predicted_at: datetime) -> list[str]:
    return list(
        db.scalars(
            select(Match.id)
            .where(Match.status == "scheduled", Match.kickoff_at > predicted_at)
            .order_by(Match.kickoff_at.asc(), Match.id.asc())
        ).all()
    )


def _reload_prediction_run(db: Session, run_id: str) -> PredictionRun:
    run = db.get(PredictionRun, run_id)
    if run is None:
        raise RuntimeError(f"Prediction run disappeared during snapshot generation: {run_id}")
    return run


def supersede_current_predictions(
    db: Session,
    *,
    match_id: str,
    prediction_type: str,
    keep_prediction_id: str | None = None,
) -> int:
    statement = (
        update(MatchPrediction)
        .where(
            MatchPrediction.match_id == match_id,
            MatchPrediction.prediction_type == prediction_type,
            MatchPrediction.status == "current",
        )
        .values(status="superseded")
    )
    if keep_prediction_id is not None:
        statement = statement.where(MatchPrediction.id != keep_prediction_id)
    result = db.execute(statement.execution_options(synchronize_session="fetch"))
    return int(result.rowcount or 0)


def supersede_current_predictions_outside_live_scope(
    db: Session,
    *,
    live_match_ids: list[str],
    prediction_type: str,
) -> int:
    statement = (
        update(MatchPrediction)
        .where(
            MatchPrediction.status == "current",
            MatchPrediction.prediction_type == prediction_type,
            MatchPrediction.match_id.not_in(live_match_ids),
        )
        .values(status="superseded")
    )
    result = db.execute(statement.execution_options(synchronize_session="fetch"))
    return int(result.rowcount or 0)


def cleanup_duplicate_current_predictions(db: Session) -> int:
    """Supersede legacy duplicate current rows, keeping the newest row per match/type."""
    rows = db.scalars(
        select(MatchPrediction)
        .where(
            MatchPrediction.status == "current",
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .order_by(
            MatchPrediction.match_id.asc(),
            MatchPrediction.prediction_type.asc(),
            MatchPrediction.predicted_at.desc(),
            MatchPrediction.id.desc(),
        )
    ).all()
    seen: set[tuple[str, str]] = set()
    changed = 0
    for row in rows:
        key = (row.match_id, row.prediction_type)
        if key not in seen:
            seen.add(key)
            continue
        row.status = "superseded"
        changed += 1
    return changed


def _load_prediction_features(
    db: Session,
    *,
    match: Match,
    predicted_at: datetime,
) -> dict[str, object]:
    row = build_prediction_feature_row(
        db,
        match=match,
        prediction_time=predicted_at,
    )
    if row.feature_version != TRAINING_FEATURE_VERSION:
        return {}
    return row.features


def load_active_prediction_artifact(
    db: Session,
    *,
    predicted_at: datetime,
) -> ActivePredictionArtifact:
    model_result = load_active_artifact(
        db,
        model_key="blender_v2",
        predicted_at=predicted_at,
    )
    if model_result.payload is None:
        return ActivePredictionArtifact(
            model_version=MODEL_VERSION,
            payload=None,
            status=model_result.status,
            fallback_reason=model_result.fallback_reason,
            calibration_version=CALIBRATION_VERSION,
            calibration_payload=None,
            calibration_status="skipped_model_not_loaded",
        )
    calibration_result = load_active_artifact(
        db,
        model_key="temperature_calibration",
        predicted_at=predicted_at,
        alert_on_failure=False,
    )
    return ActivePredictionArtifact(
        model_version=model_result.artifact.model_version if model_result.artifact else "blender_v2",
        payload=model_result.payload,
        status=model_result.status,
        fallback_reason=model_result.fallback_reason,
        calibration_version=(
            calibration_result.artifact.model_version
            if calibration_result.artifact is not None and calibration_result.payload is not None
            else CALIBRATION_VERSION
        ),
        calibration_payload=calibration_result.payload,
        calibration_status=calibration_result.status,
    )


def store_match_prediction(
    db: Session,
    *,
    run: PredictionRun,
    match: Match,
    elo_model: EloModel,
    poisson_model: PoissonScoreModel,
    predicted_at: datetime,
    feature_values: dict[str, object] | None = None,
    active_calibration: ActiveCalibration | None = None,
    active_artifact: ActivePredictionArtifact | None = None,
    model_version: str = MODEL_VERSION,
    calibration_version: str | None = None,
    prediction_type: str = PREDICTION_TYPE,
) -> MatchPrediction:
    active_calibration = active_calibration or ActiveCalibration(CALIBRATION_VERSION)
    active_artifact = active_artifact or ActivePredictionArtifact(
        model_version=MODEL_VERSION,
        payload=None,
        status="missing",
        fallback_reason="no_promoted_artifact",
        calibration_version=CALIBRATION_VERSION,
        calibration_payload=None,
        calibration_status="missing",
    )
    calibration_version = calibration_version or active_calibration.calibration_version
    elo_probabilities = elo_model.predict(
        home_team_id=match.home_team_id,
        away_team_id=match.away_team_id,
        is_neutral_site=match.is_neutral_site,
    )
    poisson_probabilities, poisson_diagnostics = poisson_model.predict(
        home_team_id=match.home_team_id,
        away_team_id=match.away_team_id,
        is_neutral_site=match.is_neutral_site,
    )
    unadjusted_blend_probabilities = fixed_blend_probabilities_unadjusted(
        elo_probabilities,
        poisson_probabilities,
    )
    blend_probabilities = apply_close_match_draw_lift(unadjusted_blend_probabilities)
    draw_adjustment = draw_adjustment_details(unadjusted_blend_probabilities)
    tournament_context_probabilities, tournament_context_details = (
        apply_tournament_context_adjustment(
            blend_probabilities,
            feature_values=feature_values,
        )
    )
    model_probabilities = tournament_context_probabilities
    artifact_component_probabilities: dict[str, WdlProbabilities] = {}
    if active_artifact.payload is not None:
        artifact_result = apply_blender_v2_artifact(
            active_artifact.payload,
            baseline_probabilities=tournament_context_probabilities,
            feature_values=feature_values or {},
        )
        artifact_component_probabilities = artifact_result["components"]
        model_probabilities = artifact_result["probabilities"]
    if active_calibration.is_trained:
        final_probabilities = active_calibration.apply(
            model_probabilities,
            feature_values=feature_values,
        )
    elif active_artifact.calibration_payload is not None:
        final_probabilities = apply_temperature_artifact(
            model_probabilities,
            active_artifact.calibration_payload,
        )
    else:
        final_probabilities = model_probabilities
    consensus = latest_external_consensus(db, match_id=match.id, predicted_at=predicted_at)
    prediction = mutable_draft_prediction(db, match=match, predicted_at=predicted_at)
    if prediction is None:
        prediction = MatchPrediction(
            id=stable_entity_id(
                "pred",
                match.id,
                run.id,
                predicted_at.isoformat(),
                readable=match.id,
            ),
            match_id=match.id,
        )
        db.add(prediction)
    else:
        prediction.components.clear()

    prediction.prediction_run_id = run.id
    prediction.model_version = model_version
    prediction.feature_version = FEATURE_VERSION
    prediction.calibration_version = calibration_version
    prediction.predicted_at = predicted_at
    prediction.prediction_type = prediction_type
    prediction.raw_p_home = tournament_context_probabilities.p_home
    prediction.raw_p_draw = tournament_context_probabilities.p_draw
    prediction.raw_p_away = tournament_context_probabilities.p_away
    prediction.p_home = final_probabilities.p_home
    prediction.p_draw = final_probabilities.p_draw
    prediction.p_away = final_probabilities.p_away
    prediction.predicted_class = predicted_class_for(final_probabilities)
    prediction.confidence = confidence_for(final_probabilities)
    prediction.entropy = entropy_for(final_probabilities)
    prediction.is_calibrated = publication_calibration_is_trained(
        active_calibration=active_calibration,
        active_artifact=active_artifact,
    )
    if prediction_type != "historical_backtest":
        supersede_current_predictions(
            db,
            match_id=match.id,
            prediction_type=prediction_type,
            keep_prediction_id=prediction.id,
        )
    prediction.status = "current"
    prediction.result_wdl = None
    prediction.log_loss = None
    prediction.brier_score = None
    prediction.ranked_probability_score = None
    lineup_data = build_match_lineup_snapshot(
        db,
        match=match,
        match_prediction_id=prediction.id,
        prediction_time_utc=predicted_at,
    )
    stage5_data = build_stage5_match_features(
        db,
        match=match,
        lineup_data=lineup_data,
        prediction_time_utc=predicted_at,
    )
    prediction.components = build_components(
        prediction_id=prediction.id,
        match=match,
        elo_model=elo_model,
        elo_probabilities=elo_probabilities,
        poisson_probabilities=poisson_probabilities,
        poisson_diagnostics=poisson_diagnostics,
        blend_probabilities=final_probabilities,
        pure_model_probabilities=tournament_context_probabilities,
        unadjusted_blend_probabilities=unadjusted_blend_probabilities,
        draw_adjustment=draw_adjustment,
        tournament_context_probabilities=tournament_context_probabilities,
        tournament_context_details=tournament_context_details,
        stage5_data=stage5_data,
        consensus=consensus,
        artifact_component_probabilities=artifact_component_probabilities,
        active_artifact=active_artifact,
    )
    prediction.lineup_snapshot = build_lineup_feature_snapshot(
        prediction_id=prediction.id,
        lineup_data=lineup_data,
        created_at=predicted_at,
    )
    prediction.match_feature_snapshot = build_match_feature_snapshot(
        prediction_id=prediction.id,
        stage5_data=stage5_data,
        computed_at=predicted_at,
    )
    prediction.predicted_at = ensure_utc(prediction.predicted_at)
    return prediction


def load_active_calibration(
    db: Session,
    *,
    predicted_at: datetime,
) -> ActiveCalibration:
    run = latest_eligible_calibration_run(db, predicted_at=predicted_at)
    if run is not None:
        return _active_calibration_from_run(run)
    return ActiveCalibration(calibration_version=CALIBRATION_VERSION)


def latest_eligible_calibration_run(
    db: Session,
    *,
    predicted_at: datetime | None = None,
) -> CalibrationRun | None:
    statement = select(CalibrationRun).where(
        CalibrationRun.status == "completed",
        CalibrationRun.completed_at.is_not(None),
        CalibrationRun.warning.is_(None),
        CalibrationRun.calibration_version != CALIBRATION_VERSION,
    )
    if predicted_at is not None:
        statement = statement.where(CalibrationRun.completed_at <= predicted_at)
    runs = db.scalars(
        statement.order_by(CalibrationRun.completed_at.desc(), CalibrationRun.id.desc())
    ).all()
    for run in runs:
        if _active_calibration_from_run(run).is_trained:
            return run
    return None


def _active_calibration_from_run(run: CalibrationRun) -> ActiveCalibration:
    feature_blend_model = _load_feature_blend_model(run.parameters_json)
    if feature_blend_model is not None:
        return ActiveCalibration(
            calibration_version=run.calibration_version,
            feature_blend_model=feature_blend_model,
            promoted_feature_groups=feature_blend_model.promoted_feature_groups,
            is_trained=True,
        )
    biases = _coerce_float_sequence(run.parameters_json.get("biases"), length=3)
    if biases is None:
        return ActiveCalibration(calibration_version=run.calibration_version)
    return ActiveCalibration(
        calibration_version=run.calibration_version,
        biases=(biases[0], biases[1], biases[2]),
        is_trained=True,
    )


def _apply_feature_blend(
    probabilities: WdlProbabilities,
    *,
    model: LearnedFeatureBlendModel,
    feature_values: Mapping[str, object] | None,
) -> WdlProbabilities:
    epsilon = 1e-6
    logits = [
        log(max(epsilon, probability)) + bias
        for probability, bias in zip(probabilities.as_tuple(), model.class_biases)
    ]
    for feature_name in model.feature_names:
        raw_value = feature_values.get(feature_name) if feature_values is not None else None
        normalized_value = _feature_value_as_float(raw_value)
        if normalized_value is None:
            continue
        mean = model.means.get(feature_name, 0.0)
        scale = model.scales.get(feature_name, 1.0)
        if not isfinite(scale) or scale == 0.0:
            scale = 1.0
        normalized = (normalized_value - mean) / scale
        coefficients = model.coefficients.get(feature_name, (0.0, 0.0, 0.0))
        for class_index in range(3):
            logits[class_index] += coefficients[class_index] * normalized
    max_logit = max(logits)
    exps = [exp(logit - max_logit) for logit in logits]
    return normalize_probability_triplet(exps[0], exps[1], exps[2])


def _feature_value_as_float(raw_value: object) -> float | None:
    if raw_value is None:
        return None
    if isinstance(raw_value, bool):
        return 1.0 if raw_value else 0.0
    if not isinstance(raw_value, (int, float)) or isinstance(raw_value, bool):
        return None
    value = float(raw_value)
    return value if isfinite(value) else None


def _load_feature_blend_model(
    parameters_json: Mapping[str, object],
) -> LearnedFeatureBlendModel | None:
    if parameters_json.get("artifact_type") != FEATURE_BLENDER_ARTIFACT:
        return None
    raw_final_model = parameters_json.get("final_model")
    if not isinstance(raw_final_model, Mapping):
        return None
    feature_names = _coerce_string_sequence(raw_final_model.get("feature_names"))
    if feature_names is None:
        return None
    means = _coerce_float_dict(raw_final_model.get("means"))
    scales = _coerce_float_dict(raw_final_model.get("scales"))
    class_biases = _coerce_float_sequence(raw_final_model.get("class_biases"), length=3)
    if class_biases is None:
        return None
    coefficients = _coerce_float_coefficients(raw_final_model.get("coefficients"))
    promoted_feature_groups = _coerce_string_sequence(
        parameters_json.get("promoted_feature_groups"),
        default=(),
    )
    feature_version = parameters_json.get("feature_version")
    return LearnedFeatureBlendModel(
        feature_names=feature_names,
        means=means,
        scales=scales,
        class_biases=class_biases,
        coefficients={
            feature_name: coefficients.get(feature_name, (0.0, 0.0, 0.0))
            for feature_name in feature_names
        },
        promoted_feature_groups=promoted_feature_groups,
        feature_version=feature_version if isinstance(feature_version, str) else None,
    )


def _load_feature_blend_model_from_payload(
    payload: Mapping[str, object],
) -> LearnedFeatureBlendModel | None:
    raw_final_model = payload.get("final_model")
    if not isinstance(raw_final_model, Mapping):
        return None
    feature_names = _coerce_string_sequence(raw_final_model.get("feature_names"))
    if feature_names is None:
        return None
    class_biases = _coerce_float_sequence(raw_final_model.get("class_biases"), length=3)
    if class_biases is None:
        return None
    coefficients = _coerce_float_coefficients(raw_final_model.get("coefficients"))
    promoted_feature_groups = _coerce_string_sequence(
        payload.get("promoted_feature_groups"),
        default=(),
    )
    feature_version = payload.get("feature_version")
    return LearnedFeatureBlendModel(
        feature_names=feature_names,
        means=_coerce_float_dict(raw_final_model.get("means")),
        scales=_coerce_float_dict(raw_final_model.get("scales")),
        class_biases=class_biases,
        coefficients={
            feature_name: coefficients.get(feature_name, (0.0, 0.0, 0.0))
            for feature_name in feature_names
        },
        promoted_feature_groups=promoted_feature_groups,
        feature_version=feature_version if isinstance(feature_version, str) else None,
    )


def apply_blender_v2_artifact(
    payload: Mapping[str, object],
    *,
    baseline_probabilities: WdlProbabilities,
    feature_values: Mapping[str, object],
) -> dict[str, object]:
    feature_blender_payload = payload.get("feature_blender")
    feature_blender_probabilities = baseline_probabilities
    if isinstance(feature_blender_payload, Mapping):
        feature_blender_model = _load_feature_blend_model_from_payload(feature_blender_payload)
        if feature_blender_model is not None:
            feature_blender_probabilities = _apply_feature_blend(
                baseline_probabilities,
                model=feature_blender_model,
                feature_values=feature_values,
            )
    lightgbm_payload = payload.get("lightgbm")
    if isinstance(lightgbm_payload, Mapping):
        lightgbm_probabilities = metric_triplet_to_wdl(
            predict_lightgbm_payload(lightgbm_payload, feature_values)
        )
    else:
        lightgbm_probabilities = baseline_probabilities
    lightgbm_weight = _coerce_float(payload.get("lightgbm_weight"))
    if lightgbm_weight is None:
        lightgbm_weight = 0.5
    lightgbm_weight = max(0.0, min(1.0, lightgbm_weight))
    feature_weight = 1.0 - lightgbm_weight
    probabilities = normalize_probability_triplet(
        feature_weight * feature_blender_probabilities.p_home
        + lightgbm_weight * lightgbm_probabilities.p_home,
        feature_weight * feature_blender_probabilities.p_draw
        + lightgbm_weight * lightgbm_probabilities.p_draw,
        feature_weight * feature_blender_probabilities.p_away
        + lightgbm_weight * lightgbm_probabilities.p_away,
    )
    return {
        "probabilities": probabilities,
        "components": {
            "feature_blender_v1": feature_blender_probabilities,
            "lightgbm_multiclass": lightgbm_probabilities,
            "blender_v2": probabilities,
        },
    }


def apply_temperature_artifact(
    probabilities: WdlProbabilities,
    payload: Mapping[str, object],
) -> WdlProbabilities:
    temperature = _coerce_float(payload.get("temperature")) or 1.0
    calibrated = apply_metric_temperature(
        ProbabilityTriplet(probabilities.p_home, probabilities.p_draw, probabilities.p_away),
        temperature=temperature,
    )
    return metric_triplet_to_wdl(calibrated)


def metric_triplet_to_wdl(probabilities: ProbabilityTriplet) -> WdlProbabilities:
    return normalize_probability_triplet(
        probabilities.p_home,
        probabilities.p_draw,
        probabilities.p_away,
    )


def apply_tournament_context_adjustment(
    probabilities: WdlProbabilities,
    *,
    feature_values: Mapping[str, object] | None,
) -> tuple[WdlProbabilities, dict[str, object]]:
    features = tournament_context_features(feature_values)
    has_group_context = any(
        features[key] is not None
        for key in (
            "home_group_match_number",
            "away_group_match_number",
            "home_must_win_pressure",
            "away_must_win_pressure",
            "home_rotation_risk",
            "away_rotation_risk",
        )
    )
    if not has_group_context:
        return probabilities, {
            "applied": False,
            "included_in_blender": False,
            "features": features,
            "reason": "group_standings_context_unavailable",
        }

    must_win_diff = safe_numeric_diff(
        features["home_must_win_pressure"],
        features["away_must_win_pressure"],
    )
    rotation_diff = safe_numeric_diff(
        features["home_rotation_risk"],
        features["away_rotation_risk"],
    )
    points_diff = features["standings_points_per_match_diff"] or 0.0
    goal_diff = safe_numeric_diff(
        features["home_standings_goal_diff_per_match"],
        features["away_standings_goal_diff_per_match"],
    )
    home_logit_lift = clamp_float(
        0.16 * must_win_diff
        - 0.22 * rotation_diff
        + 0.01 * points_diff
        + 0.01 * goal_diff,
        -TOURNAMENT_CONTEXT_MAX_HOME_LOGIT_LIFT,
        TOURNAMENT_CONTEXT_MAX_HOME_LOGIT_LIFT,
    )
    average_rotation = average_available(
        features["home_rotation_risk"],
        features["away_rotation_risk"],
    )
    draw_logit_lift = clamp_float(
        -0.05 * abs(must_win_diff) + 0.04 * average_rotation,
        -TOURNAMENT_CONTEXT_MAX_DRAW_LOGIT_LIFT,
        TOURNAMENT_CONTEXT_MAX_DRAW_LOGIT_LIFT,
    )
    epsilon = 1e-6
    logits = [
        log(max(epsilon, probabilities.p_home)) + home_logit_lift,
        log(max(epsilon, probabilities.p_draw)) + draw_logit_lift,
        log(max(epsilon, probabilities.p_away)) - home_logit_lift,
    ]
    max_logit = max(logits)
    exps = [exp(logit - max_logit) for logit in logits]
    adjusted = normalize_probability_triplet(exps[0], exps[1], exps[2])
    return adjusted, {
        "applied": True,
        "included_in_blender": True,
        "policy": "group_standings_pressure_logit_adjustment",
        "features": features,
        "logit_lifts": {
            "home": home_logit_lift,
            "draw": draw_logit_lift,
            "away": -home_logit_lift,
            "max_home_abs": TOURNAMENT_CONTEXT_MAX_HOME_LOGIT_LIFT,
            "max_draw_abs": TOURNAMENT_CONTEXT_MAX_DRAW_LOGIT_LIFT,
        },
        "input_probabilities": probability_dict(probabilities),
        "output_probabilities": probability_dict(adjusted),
    }


def tournament_context_features(
    feature_values: Mapping[str, object] | None,
) -> dict[str, float | None]:
    keys = (
        "home_group_match_number",
        "away_group_match_number",
        "home_standings_points_per_match",
        "away_standings_points_per_match",
        "standings_points_per_match_diff",
        "home_standings_goal_diff_per_match",
        "away_standings_goal_diff_per_match",
        "home_must_win_pressure",
        "away_must_win_pressure",
        "must_win_pressure_diff",
        "home_rotation_risk",
        "away_rotation_risk",
        "rotation_risk_diff",
    )
    if feature_values is None:
        return {key: None for key in keys}
    return {
        key: _feature_value_as_float(feature_values.get(key))
        for key in keys
    }


def safe_numeric_diff(left: float | None, right: float | None) -> float:
    if left is None or right is None:
        return 0.0
    return left - right


def average_available(*values: float | None) -> float:
    materialized = [value for value in values if value is not None]
    if not materialized:
        return 0.0
    return sum(materialized) / len(materialized)


def clamp_float(value: float, minimum: float, maximum: float) -> float:
    return min(maximum, max(minimum, value))


def _coerce_string_sequence(
    raw_sequence: object,
    default: tuple[str, ...] | None = None,
) -> tuple[str, ...] | None:
    if raw_sequence is None:
        return default
    if not isinstance(raw_sequence, (list, tuple)):
        return None
    values = []
    for value in raw_sequence:
        if not isinstance(value, str):
            return None
        values.append(value)
    return tuple(values)


def _coerce_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    numeric = float(value)
    return numeric if isfinite(numeric) else None


def _coerce_float_sequence(
    raw_sequence: object,
    *,
    length: int,
) -> tuple[float, ...] | None:
    if not isinstance(raw_sequence, (list, tuple)):
        return None
    if len(raw_sequence) != length:
        return None
    values = []
    for value in raw_sequence:
        numeric = _coerce_float(value)
        if numeric is None:
            return None
        values.append(numeric)
    return tuple(values)


def _coerce_float_dict(raw_values: object) -> dict[str, float]:
    if not isinstance(raw_values, Mapping):
        return {}
    values: dict[str, float] = {}
    for key, value in raw_values.items():
        if not isinstance(key, str):
            continue
        numeric = _coerce_float(value)
        if numeric is not None:
            values[key] = numeric
    return values


def _coerce_float_coefficients(
    raw_coefficients: object,
) -> dict[str, tuple[float, float, float]]:
    if not isinstance(raw_coefficients, Mapping):
        return {}
    coefficients: dict[str, tuple[float, float, float]] = {}
    for key, values in raw_coefficients.items():
        if not isinstance(key, str):
            continue
        numeric = _coerce_float_sequence(values, length=3)
        if numeric is None:
            continue
        coefficients[key] = (numeric[0], numeric[1], numeric[2])
    return coefficients


def latest_external_consensus(
    db: Session,
    *,
    match_id: str,
    predicted_at: datetime,
) -> ExternalConsensusSnapshot | None:
    return db.scalars(
        select(ExternalConsensusSnapshot)
        .where(
            ExternalConsensusSnapshot.match_id == match_id,
            ExternalConsensusSnapshot.as_of_date <= predicted_at,
        )
        .order_by(
            ExternalConsensusSnapshot.as_of_date.desc(),
            ExternalConsensusSnapshot.id.desc(),
        )
    ).first()


def build_lineup_feature_snapshot(
    *,
    prediction_id: str,
    lineup_data: MatchLineupSnapshotData,
    created_at: datetime,
) -> LineupFeatureSnapshot:
    return LineupFeatureSnapshot(
        id=stable_entity_id("lineup_snapshot", prediction_id, readable=lineup_data.match_id),
        match_prediction_id=prediction_id,
        match_id=lineup_data.match_id,
        prediction_time_utc=lineup_data.prediction_time_utc,
        home_status=lineup_data.home.status,
        away_status=lineup_data.away.status,
        home_formation=lineup_data.home.formation,
        away_formation=lineup_data.away.formation,
        expected_xi_value_home=lineup_data.features["expected_xi_value_home"],
        expected_xi_value_away=lineup_data.features["expected_xi_value_away"],
        xi_value_diff=lineup_data.features["xi_value_diff"],
        attack_value_vs_defense_diff=lineup_data.features["attack_value_vs_defense_diff"],
        midfield_value_diff=lineup_data.features["midfield_value_diff"],
        gk_value_diff=lineup_data.features["gk_value_diff"],
        expected_missing_value_home=lineup_data.features["expected_missing_value_home"],
        expected_missing_value_away=lineup_data.features["expected_missing_value_away"],
        lineup_certainty_home=lineup_data.features["lineup_certainty_home"],
        lineup_certainty_away=lineup_data.features["lineup_certainty_away"],
        lineup_certainty_diff=lineup_data.features["lineup_certainty_diff"],
        features_json=lineup_data.to_feature_json(),
        created_at=created_at,
    )


def build_match_feature_snapshot(
    *,
    prediction_id: str,
    stage5_data: Stage5MatchFeatureData,
    computed_at: datetime,
) -> MatchFeatureSnapshot:
    features = stage5_data.features
    return MatchFeatureSnapshot(
        id=stable_entity_id("match_features", prediction_id, readable=stage5_data.match_id),
        match_prediction_id=prediction_id,
        match_id=stage5_data.match_id,
        feature_version=stage5_data.feature_version,
        chemistry_feature_version=stage5_data.chemistry.feature_version,
        matchup_feature_version=stage5_data.matchups.feature_version,
        prediction_time_utc=stage5_data.prediction_time_utc,
        computed_at=computed_at,
        lineup_chemistry_home=features["lineup_chemistry_home"],
        lineup_chemistry_away=features["lineup_chemistry_away"],
        lineup_chemistry_diff=features["lineup_chemistry_diff"],
        defensive_chemistry_diff=features["defensive_chemistry_diff"],
        midfield_chemistry_diff=features["midfield_chemistry_diff"],
        attacking_chemistry_diff=features["attacking_chemistry_diff"],
        left_side_chemistry_diff=features["left_side_chemistry_diff"],
        right_side_chemistry_diff=features["right_side_chemistry_diff"],
        central_spine_continuity_diff=features["central_spine_continuity_diff"],
        formation_stability_diff=features["formation_stability_diff"],
        left_side_matchup=features["left_side_matchup"],
        right_side_matchup=features["right_side_matchup"],
        central_matchup=features["central_matchup"],
        aerial_matchup=features["aerial_matchup"],
        set_piece_matchup=features["set_piece_matchup"],
        transition_matchup=features["transition_matchup"],
        zone_matchup_diff=features["zone_matchup_diff"],
        style_matchup_diff=features["style_matchup_diff"],
        chemistry_matchup_diff=features["chemistry_matchup_diff"],
        attack_vs_defense_value_diff=features["attack_vs_defense_value_diff"],
        midfield_control_diff=features["midfield_control_diff"],
        gk_shot_stopping_diff=features["gk_shot_stopping_diff"],
        features_jsonb=stage5_data.to_feature_json(),
    )


def mutable_draft_prediction(
    db: Session,
    *,
    match: Match,
    predicted_at: datetime,
) -> MatchPrediction | None:
    if ensure_utc(match.kickoff_at) <= predicted_at:
        return None
    return db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id == match.id, MatchPrediction.status == "draft")
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.desc())
    ).first()


def blend_probabilities_fixed(
    elo_probabilities: WdlProbabilities,
    poisson_probabilities: WdlProbabilities,
) -> WdlProbabilities:
    unadjusted = fixed_blend_probabilities_unadjusted(
        elo_probabilities,
        poisson_probabilities,
    )
    return apply_close_match_draw_lift(unadjusted)


def fixed_blend_probabilities_unadjusted(
    elo_probabilities: WdlProbabilities,
    poisson_probabilities: WdlProbabilities,
) -> WdlProbabilities:
    return normalize_probability_triplet(
        ELO_WEIGHT * elo_probabilities.p_home + POISSON_WEIGHT * poisson_probabilities.p_home,
        ELO_WEIGHT * elo_probabilities.p_draw + POISSON_WEIGHT * poisson_probabilities.p_draw,
        ELO_WEIGHT * elo_probabilities.p_away + POISSON_WEIGHT * poisson_probabilities.p_away,
    )


def apply_close_match_draw_lift(probabilities: WdlProbabilities) -> WdlProbabilities:
    details = draw_adjustment_details(probabilities)
    return normalize_probability_triplet(
        probabilities.p_home,
        probabilities.p_draw * exp(details["logit_lift"]),
        probabilities.p_away,
    )


def draw_adjustment_details(probabilities: WdlProbabilities) -> dict[str, float | str]:
    side_gap = abs(probabilities.p_home - probabilities.p_away)
    balance = max(0.0, 1.0 - min(side_gap / DRAW_CLOSE_MATCH_MARGIN, 1.0))
    logit_lift = DRAW_CLOSE_MATCH_MAX_LOGIT_LIFT * balance
    return {
        "policy": "close_match_draw_logit_lift",
        "margin": DRAW_CLOSE_MATCH_MARGIN,
        "max_logit_lift": DRAW_CLOSE_MATCH_MAX_LOGIT_LIFT,
        "home_away_gap": side_gap,
        "balance": balance,
        "logit_lift": logit_lift,
    }


def build_components(
    *,
    prediction_id: str,
    match: Match,
    elo_model: EloModel,
    elo_probabilities: WdlProbabilities,
    poisson_probabilities: WdlProbabilities,
    poisson_diagnostics: dict[str, float],
    blend_probabilities: WdlProbabilities,
    pure_model_probabilities: WdlProbabilities,
    unadjusted_blend_probabilities: WdlProbabilities,
    draw_adjustment: dict[str, float | str],
    tournament_context_probabilities: WdlProbabilities,
    tournament_context_details: dict[str, object],
    stage5_data: Stage5MatchFeatureData,
    consensus: ExternalConsensusSnapshot | None = None,
    artifact_component_probabilities: dict[str, WdlProbabilities] | None = None,
    active_artifact: ActivePredictionArtifact | None = None,
) -> list[PredictionComponent]:
    elo_diff = elo_model.adjusted_elo_diff(
        home_team_id=match.home_team_id,
        away_team_id=match.away_team_id,
        is_neutral_site=match.is_neutral_site,
    )
    components = [
        component(
            prediction_id=prediction_id,
            name="elo",
            probabilities=elo_probabilities,
            blend_probabilities=blend_probabilities,
            impact_reference_probabilities=uniform_probabilities(),
            impact_reference="uninformative_prior",
            weight=ELO_WEIGHT,
            summary=elo_summary(elo_diff=elo_diff, is_neutral_site=match.is_neutral_site),
            details={
                "elo_home": elo_model.rating_for(match.home_team_id),
                "elo_away": elo_model.rating_for(match.away_team_id),
                "elo_diff": elo_diff,
                "home_advantage": elo_model.effective_home_advantage(
                    is_neutral_site=match.is_neutral_site
                ),
            },
        ),
        component(
            prediction_id=prediction_id,
            name="poisson_score_model",
            probabilities=poisson_probabilities,
            blend_probabilities=blend_probabilities,
            impact_reference_probabilities=elo_probabilities,
            impact_reference="elo",
            weight=POISSON_WEIGHT,
            summary="Poisson score model converts expected goals into W-D-L probabilities.",
            details=poisson_diagnostics,
        ),
        component(
            prediction_id=prediction_id,
            name="blend",
            probabilities=blend_probabilities,
            blend_probabilities=blend_probabilities,
            impact_reference_probabilities=unadjusted_blend_probabilities,
            impact_reference="fixed_elo_poisson_before_draw_lift",
            weight=1.0,
            summary="Fixed blend combines 45% Elo and 55% Poisson probabilities.",
            details={
                "elo_weight": ELO_WEIGHT,
                "poisson_score_model_weight": POISSON_WEIGHT,
                "draw_adjustment": draw_adjustment,
                "tournament_context": tournament_context_details,
                "unadjusted_probabilities": probability_dict(unadjusted_blend_probabilities),
            },
        ),
        component(
            prediction_id=prediction_id,
            name="chemistry",
            probabilities=blend_probabilities,
            blend_probabilities=blend_probabilities,
            impact_reference_probabilities=blend_probabilities,
            impact_reference="blend",
            weight=0.0,
            summary=chemistry_summary(stage5_data),
            details={
                "feature_version": stage5_data.chemistry.feature_version,
                "included_in_blender": False,
                "training_feature_group": "chemistry",
                "validated_lift": pending_validation_lift(),
                "features": stage5_data.chemistry.features,
                "home": stage5_data.chemistry.home.summary(),
                "away": stage5_data.chemistry.away.summary(),
                "warnings": [warning.__dict__ for warning in stage5_data.chemistry.warnings],
            },
        ),
        component(
            prediction_id=prediction_id,
            name="matchup",
            probabilities=blend_probabilities,
            blend_probabilities=blend_probabilities,
            impact_reference_probabilities=blend_probabilities,
            impact_reference="chemistry",
            weight=0.0,
            summary=matchup_summary(stage5_data),
            details={
                "feature_version": stage5_data.matchups.feature_version,
                "included_in_blender": False,
                "training_feature_group": "matchup",
                "validated_lift": pending_validation_lift(),
                "features": stage5_data.matchups.features,
                "explanations": stage5_data.matchups.explanations,
                "warnings": [warning.__dict__ for warning in stage5_data.matchups.warnings],
            },
        ),
    ]
    if tournament_context_details.get("applied"):
        components.append(
            component(
                prediction_id=prediction_id,
                name="tournament_context",
                probabilities=tournament_context_probabilities,
                blend_probabilities=blend_probabilities,
                impact_reference_probabilities=pure_model_probabilities,
                impact_reference="pre_tournament_context",
                weight=0.0,
                summary=tournament_context_summary(tournament_context_details),
                details=tournament_context_details,
            )
        )
    if consensus is not None:
        consensus_probabilities = normalize_probability_triplet(
            consensus.p_home,
            consensus.p_draw,
            consensus.p_away,
        )
        components.append(
            component(
                prediction_id=prediction_id,
                name="external_consensus",
                probabilities=consensus_probabilities,
                blend_probabilities=blend_probabilities,
                impact_reference_probabilities=pure_model_probabilities,
                impact_reference="pure_model",
                weight=0.0,
                summary=external_consensus_summary(
                    pure_model_probabilities=pure_model_probabilities,
                    consensus_probabilities=consensus_probabilities,
                ),
                details={
                    "mode": "benchmark_only",
                    "included_in_blender": False,
                    "source": consensus.source,
                    "as_of_date": ensure_utc(consensus.as_of_date).isoformat(),
                    "consensus_entropy": consensus.consensus_entropy,
                    "pure_model_probabilities": probability_dict(pure_model_probabilities),
                    "calibrated_model_probabilities": probability_dict(blend_probabilities),
                    "consensus_probabilities": probability_dict(consensus_probabilities),
                    "model_minus_consensus_home": round(
                        pure_model_probabilities.p_home - consensus_probabilities.p_home,
                        6,
                    ),
                    "model_minus_consensus_draw": round(
                        pure_model_probabilities.p_draw - consensus_probabilities.p_draw,
                        6,
                    ),
                    "model_minus_consensus_away": round(
                        pure_model_probabilities.p_away - consensus_probabilities.p_away,
                        6,
                    ),
                    "metadata": consensus.metadata_json,
                },
            )
        )
    artifact_component_probabilities = artifact_component_probabilities or {}
    for name in ("feature_blender_v1", "lightgbm_multiclass", "blender_v2"):
        probabilities = artifact_component_probabilities.get(name)
        if probabilities is None:
            continue
        components.append(
            component(
                prediction_id=prediction_id,
                name=name,
                probabilities=probabilities,
                blend_probabilities=blend_probabilities,
                impact_reference_probabilities=pure_model_probabilities,
                impact_reference="pre_artifact_model",
                weight=1.0 if name == "blender_v2" else 0.0,
                summary=learned_component_summary(name),
                details={
                    "included_in_blender": name != "feature_blender_v1",
                    "artifact_status": active_artifact.status if active_artifact else "unknown",
                    "artifact_version": active_artifact.model_version if active_artifact else None,
                    "validated_lift": validation_lift_for_component(name, active_artifact),
                },
            )
        )
    return components


def component(
    *,
    prediction_id: str,
    name: str,
    probabilities: WdlProbabilities,
    blend_probabilities: WdlProbabilities,
    impact_reference_probabilities: WdlProbabilities | None = None,
    impact_reference: str = "final_model",
    weight: float,
    summary: str,
    details: dict[str, object],
) -> PredictionComponent:
    reference = impact_reference_probabilities or blend_probabilities
    probability_delta = probability_delta_dict(probabilities, reference)
    details_with_impact = dict(details)
    details_with_impact.setdefault("probability_delta", probability_delta)
    details_with_impact.setdefault("impact_reference", impact_reference)
    return PredictionComponent(
        id=stable_entity_id("component", prediction_id, name, readable=name),
        match_prediction_id=prediction_id,
        component_name=name,
        p_home=probabilities.p_home,
        p_draw=probabilities.p_draw,
        p_away=probabilities.p_away,
        weight=weight,
        impact_home=probability_delta["p_home"],
        impact_draw=probability_delta["p_draw"],
        impact_away=probability_delta["p_away"],
        summary=summary,
        details_json=details_with_impact,
    )


def uniform_probabilities() -> WdlProbabilities:
    return WdlProbabilities(1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)


def probability_delta_dict(
    probabilities: WdlProbabilities,
    reference: WdlProbabilities,
) -> dict[str, float]:
    return {
        "p_home": round(probabilities.p_home - reference.p_home, 6),
        "p_draw": round(probabilities.p_draw - reference.p_draw, 6),
        "p_away": round(probabilities.p_away - reference.p_away, 6),
    }


def pending_validation_lift() -> dict[str, object]:
    return {"status": "pending_walk_forward"}


def validation_lift_for_component(
    name: str,
    active_artifact: ActivePredictionArtifact | None,
) -> dict[str, object]:
    payload = active_artifact.payload if active_artifact is not None else None
    if not isinstance(payload, Mapping):
        return pending_validation_lift()
    if name == "feature_blender_v1":
        feature_blender = payload.get("feature_blender")
        if isinstance(feature_blender, Mapping):
            lifts = feature_blender.get("validation_lifts")
            if isinstance(lifts, Mapping):
                final_key = feature_blender_validation_key(feature_blender)
                lift = lifts.get(final_key)
                if isinstance(lift, Mapping):
                    return dict(lift)
    return pending_validation_lift()


def feature_blender_validation_key(payload: Mapping[str, object]) -> str:
    raw_groups = payload.get("promoted_feature_groups")
    if isinstance(raw_groups, Sequence) and not isinstance(raw_groups, (str, bytes)) and raw_groups:
        return "learned_blender:" + "+".join(str(group) for group in raw_groups)
    return "learned_calibrator"


def elo_summary(*, elo_diff: float, is_neutral_site: bool) -> str:
    venue_note = "neutral-site, no standard home advantage" if is_neutral_site else "home advantage applied"
    if abs(elo_diff) < 25:
        return f"Elo baseline rates the teams closely with {venue_note}."
    leader = "home team" if elo_diff > 0 else "away team"
    return f"Elo baseline favors the {leader} by {abs(round(elo_diff))} rating points with {venue_note}."


def chemistry_summary(stage5_data: Stage5MatchFeatureData) -> str:
    diff = stage5_data.features["lineup_chemistry_diff"]
    if abs(diff) < 0.02:
        return "Chemistry layer is close between the expected lineups and is stored for explanation only."
    leader = "home" if diff > 0 else "away"
    return f"Chemistry layer favors the {leader} side by {abs(diff):.2f}; not included in the blend."


def matchup_summary(stage5_data: Stage5MatchFeatureData) -> str:
    diff = stage5_data.features["zone_matchup_diff"]
    if abs(diff) < 0.02:
        return "Opponent-specific matchup layer is balanced and stored for explanation only."
    leader = "home" if diff > 0 else "away"
    return f"Opponent-specific matchup layer favors the {leader} side by {abs(diff):.2f}; not included in the blend."


def tournament_context_summary(details: Mapping[str, object]) -> str:
    lifts = details.get("logit_lifts")
    if not isinstance(lifts, Mapping):
        return "Tournament context used current group standings and pressure signals."
    home_lift = _coerce_float(lifts.get("home")) or 0.0
    if abs(home_lift) < 0.01:
        return "Tournament context made only a small standings-pressure adjustment."
    leader = "home" if home_lift > 0 else "away"
    return f"Tournament context shifts the matchup toward the {leader} side from group standings pressure."


def probability_dict(probabilities: WdlProbabilities) -> dict[str, float]:
    return {
        "p_home": probabilities.p_home,
        "p_draw": probabilities.p_draw,
        "p_away": probabilities.p_away,
    }


def external_consensus_summary(
    *,
    pure_model_probabilities: WdlProbabilities,
    consensus_probabilities: WdlProbabilities,
) -> str:
    gap = 0.5 * sum(
        abs(model_probability - consensus_probability)
        for model_probability, consensus_probability in zip(
            pure_model_probabilities.as_tuple(),
            consensus_probabilities.as_tuple(),
        )
    )
    if gap < 0.04:
        return "External consensus is close to the pure model and is stored as a benchmark only."
    return f"External consensus differs from the pure model by {gap:.1%}; benchmark only, not included in the blend."


def learned_component_summary(name: str) -> str:
    if name == "feature_blender_v1":
        return "Legacy learned feature blender baseline stored for model-vs-model comparison."
    if name == "lightgbm_multiclass":
        return "LightGBM multiclass learned model probabilities stored for explainability."
    return "Blender v2 combines feature-blender and LightGBM probabilities before calibration."


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
