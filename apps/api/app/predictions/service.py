from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp, log
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.features.chemistry_matchup import (
    STAGE5_FEATURE_VERSION,
    Stage5MatchFeatureData,
    build_stage5_match_features,
)
from app.features.lineups import MatchLineupSnapshotData, build_match_lineup_snapshot
from app.models import CalibrationRun, Match, MatchPrediction, PredictionComponent, PredictionRun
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

MODEL_VERSION = "wdl_snapshot_v0"
FEATURE_VERSION = STAGE5_FEATURE_VERSION
CALIBRATION_VERSION = "uncalibrated_v0"
PREDICTION_TYPE = "pre_match"
ELO_WEIGHT = 0.45
POISSON_WEIGHT = 0.55


@dataclass(frozen=True)
class ActiveCalibration:
    calibration_version: str
    biases: tuple[float, float, float] = (0.0, 0.0, 0.0)
    is_trained: bool = False

    def apply(self, probabilities: WdlProbabilities) -> WdlProbabilities:
        if not self.is_trained:
            return probabilities
        epsilon = 1e-6
        logits = [
            log(max(epsilon, probability)) + bias
            for probability, bias in zip(probabilities.as_tuple(), self.biases)
        ]
        max_logit = max(logits)
        exps = [exp(logit - max_logit) for logit in logits]
        return normalize_probability_triplet(exps[0], exps[1], exps[2])


def run_prediction_snapshots(
    db: Session,
    *,
    predicted_at: datetime | None = None,
) -> PredictionRun:
    predicted_at = ensure_utc(predicted_at or datetime.now(timezone.utc))
    active_calibration = load_active_calibration(db, predicted_at=predicted_at)
    run = PredictionRun(
        id=stable_entity_id(
            "run",
            MODEL_VERSION,
            FEATURE_VERSION,
            predicted_at.isoformat(),
            readable="stage5",
        ),
        model_version=MODEL_VERSION,
        feature_version=FEATURE_VERSION,
        calibration_version=active_calibration.calibration_version,
        started_at=predicted_at,
        completed_at=None,
        status="running",
        metadata_json={},
    )
    db.add(run)
    db.flush()

    completed_matches = list(load_completed_matches(db, predicted_at=predicted_at))
    upcoming_matches = list(load_upcoming_matches(db, predicted_at=predicted_at))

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

    for match in upcoming_matches:
        store_match_prediction(
            db,
            run=run,
            match=match,
            elo_model=elo_model,
            poisson_model=poisson_model,
            predicted_at=predicted_at,
            active_calibration=active_calibration,
        )

    run.status = "completed"
    run.completed_at = predicted_at
    run.metadata_json = {
        "completed_matches_used": len(completed_matches),
        "matches_predicted": len(upcoming_matches),
        "blend_weights": {
            "elo": ELO_WEIGHT,
            "poisson_score_model": POISSON_WEIGHT,
        },
        "calibration": {
            "version": active_calibration.calibration_version,
            "is_trained": active_calibration.is_trained,
            "biases": list(active_calibration.biases),
        },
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


def store_match_prediction(
    db: Session,
    *,
    run: PredictionRun,
    match: Match,
    elo_model: EloModel,
    poisson_model: PoissonScoreModel,
    predicted_at: datetime,
    active_calibration: ActiveCalibration | None = None,
) -> MatchPrediction:
    active_calibration = active_calibration or ActiveCalibration(CALIBRATION_VERSION)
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
    blend_probabilities = blend_probabilities_fixed(
        elo_probabilities,
        poisson_probabilities,
    )
    final_probabilities = active_calibration.apply(blend_probabilities)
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
    prediction.model_version = MODEL_VERSION
    prediction.feature_version = FEATURE_VERSION
    prediction.calibration_version = active_calibration.calibration_version
    prediction.predicted_at = predicted_at
    prediction.prediction_type = PREDICTION_TYPE
    prediction.raw_p_home = blend_probabilities.p_home
    prediction.raw_p_draw = blend_probabilities.p_draw
    prediction.raw_p_away = blend_probabilities.p_away
    prediction.p_home = final_probabilities.p_home
    prediction.p_draw = final_probabilities.p_draw
    prediction.p_away = final_probabilities.p_away
    prediction.predicted_class = predicted_class_for(final_probabilities)
    prediction.confidence = confidence_for(final_probabilities)
    prediction.entropy = entropy_for(final_probabilities)
    prediction.is_calibrated = active_calibration.is_trained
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
        stage5_data=stage5_data,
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
    return prediction


def load_active_calibration(
    db: Session,
    *,
    predicted_at: datetime,
) -> ActiveCalibration:
    runs = db.scalars(
        select(CalibrationRun)
        .where(
            CalibrationRun.status == "completed",
            CalibrationRun.completed_at.is_not(None),
            CalibrationRun.completed_at <= predicted_at,
        )
        .order_by(CalibrationRun.completed_at.desc(), CalibrationRun.id.desc())
    ).all()
    for run in runs:
        if run.warning is not None or run.calibration_version == CALIBRATION_VERSION:
            continue
        raw_biases = run.parameters_json.get("biases")
        if not isinstance(raw_biases, list) or len(raw_biases) != 3:
            continue
        return ActiveCalibration(
            calibration_version=run.calibration_version,
            biases=tuple(float(value) for value in raw_biases),  # type: ignore[arg-type]
            is_trained=True,
        )
    return ActiveCalibration(calibration_version=CALIBRATION_VERSION)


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
    return normalize_probability_triplet(
        ELO_WEIGHT * elo_probabilities.p_home + POISSON_WEIGHT * poisson_probabilities.p_home,
        ELO_WEIGHT * elo_probabilities.p_draw + POISSON_WEIGHT * poisson_probabilities.p_draw,
        ELO_WEIGHT * elo_probabilities.p_away + POISSON_WEIGHT * poisson_probabilities.p_away,
    )


def build_components(
    *,
    prediction_id: str,
    match: Match,
    elo_model: EloModel,
    elo_probabilities: WdlProbabilities,
    poisson_probabilities: WdlProbabilities,
    poisson_diagnostics: dict[str, float],
    blend_probabilities: WdlProbabilities,
    stage5_data: Stage5MatchFeatureData,
) -> list[PredictionComponent]:
    elo_diff = elo_model.adjusted_elo_diff(
        home_team_id=match.home_team_id,
        away_team_id=match.away_team_id,
        is_neutral_site=match.is_neutral_site,
    )
    return [
        component(
            prediction_id=prediction_id,
            name="elo",
            probabilities=elo_probabilities,
            blend_probabilities=blend_probabilities,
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
            weight=POISSON_WEIGHT,
            summary="Poisson score model converts expected goals into W-D-L probabilities.",
            details=poisson_diagnostics,
        ),
        component(
            prediction_id=prediction_id,
            name="blend",
            probabilities=blend_probabilities,
            blend_probabilities=blend_probabilities,
            weight=1.0,
            summary="Fixed blend combines 45% Elo and 55% Poisson probabilities.",
            details={
                "elo_weight": ELO_WEIGHT,
                "poisson_score_model_weight": POISSON_WEIGHT,
            },
        ),
        component(
            prediction_id=prediction_id,
            name="chemistry",
            probabilities=blend_probabilities,
            blend_probabilities=blend_probabilities,
            weight=0.0,
            summary=chemistry_summary(stage5_data),
            details={
                "feature_version": stage5_data.chemistry.feature_version,
                "included_in_blender": False,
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
            weight=0.0,
            summary=matchup_summary(stage5_data),
            details={
                "feature_version": stage5_data.matchups.feature_version,
                "included_in_blender": False,
                "features": stage5_data.matchups.features,
                "explanations": stage5_data.matchups.explanations,
                "warnings": [warning.__dict__ for warning in stage5_data.matchups.warnings],
            },
        ),
    ]


def component(
    *,
    prediction_id: str,
    name: str,
    probabilities: WdlProbabilities,
    blend_probabilities: WdlProbabilities,
    weight: float,
    summary: str,
    details: dict[str, object],
) -> PredictionComponent:
    return PredictionComponent(
        id=stable_entity_id("component", prediction_id, name, readable=name),
        match_prediction_id=prediction_id,
        component_name=name,
        p_home=probabilities.p_home,
        p_draw=probabilities.p_draw,
        p_away=probabilities.p_away,
        weight=weight,
        impact_home=probabilities.p_home - blend_probabilities.p_home,
        impact_draw=probabilities.p_draw - blend_probabilities.p_draw,
        impact_away=probabilities.p_away - blend_probabilities.p_away,
        summary=summary,
        details_json=details,
    )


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


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
