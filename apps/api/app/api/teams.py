from __future__ import annotations

from datetime import datetime, timezone
from statistics import mean
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.tournaments import latest_predictions_by_match, tournament_match_row
from app.db import get_db
from app.models import Match, MatchFeatureSnapshot, MatchPrediction, PredictionComponent, Team, TeamRating
from app.schemas import (
    DataQualityWarning,
    ModelWarning,
    TeamDetailResponse,
    TeamListResponse,
    TeamListRow,
    TeamMatchesResponse,
    TeamModelResultsResponse,
    TeamRatingRow,
    TeamRatingsResponse,
    TeamRef,
    TeamSummaryResponse,
)

router = APIRouter(tags=["teams"])


@router.get("/teams", response_model=TeamListResponse)
def list_teams(db: Session = Depends(get_db)) -> TeamListResponse:
    teams = db.scalars(select(Team).order_by(Team.canonical_name.asc(), Team.id.asc())).all()
    return TeamListResponse(
        generated_at=now_utc(),
        teams=[team_list_row(db, team) for team in teams],
    )


@router.get("/teams/{team_id}", response_model=TeamDetailResponse)
def get_team(team_id: str, db: Session = Depends(get_db)) -> TeamDetailResponse:
    team = load_team_or_404(db, team_id)
    matches = team_matches(db, team.id)
    predictions = team_predictions(db, team.id)
    return TeamDetailResponse(
        generated_at=now_utc(),
        team=team_ref(team),
        country_code=team.country_code,
        team_type=team.team_type,
        summary={
            "matches_total": len(matches),
            "upcoming_matches": sum(1 for match in matches if match.status == "scheduled"),
            "completed_matches": sum(1 for match in matches if match.status == "final"),
            "predictions_count": len(predictions),
        },
        warnings=team_data_warnings(matches, predictions),
    )


@router.get("/teams/{team_id}/summary", response_model=TeamSummaryResponse)
def get_team_summary(team_id: str, db: Session = Depends(get_db)) -> TeamSummaryResponse:
    team = load_team_or_404(db, team_id)
    ratings = team_rating_rows(db, team)
    model_results = team_model_results_payload(db, team)
    latest_feature = latest_team_feature_snapshot(db, team.id)
    chemistry = latest_team_chemistry_summary(latest_feature, team.id)
    return TeamSummaryResponse(
        generated_at=now_utc(),
        team=team_ref(team),
        ratings={
            "overall": ratings[0].rating_value if ratings else 1500.0,
            "source": ratings[0].source if ratings else "default",
            "as_of_date": ratings[0].as_of_date.isoformat() if ratings else now_utc().isoformat(),
        },
        lineup=latest_team_lineup_summary(latest_feature, team.id),
        chemistry=chemistry,
        model_results={
            "matches_predicted": model_results.matches_predicted,
            "log_loss": model_results.log_loss,
            "brier": model_results.brier_score,
            "calibration_note": model_results.calibration_note,
        },
        warnings=team_data_warnings(team_matches(db, team.id), team_predictions(db, team.id)),
    )


@router.get("/teams/{team_id}/ratings", response_model=TeamRatingsResponse)
def get_team_ratings(team_id: str, db: Session = Depends(get_db)) -> TeamRatingsResponse:
    team = load_team_or_404(db, team_id)
    ratings = team_rating_rows(db, team)
    warnings: list[DataQualityWarning] = []
    if not db.scalars(select(TeamRating).where(TeamRating.team_id == team.id)).first():
        warnings.append(
            DataQualityWarning(
                severity="info",
                code="derived_team_rating",
                message="No persisted team rating row exists; rating is derived from the latest Elo component.",
                team_id=team.id,
            )
        )
    return TeamRatingsResponse(
        generated_at=now_utc(),
        team=team_ref(team),
        ratings=ratings,
        warnings=warnings,
    )


@router.get("/teams/{team_id}/matches", response_model=TeamMatchesResponse)
def get_team_matches(team_id: str, db: Session = Depends(get_db)) -> TeamMatchesResponse:
    team = load_team_or_404(db, team_id)
    matches = team_matches(db, team.id)
    predictions = latest_predictions_by_match(db, matches)
    return TeamMatchesResponse(
        generated_at=now_utc(),
        team=team_ref(team),
        matches=[tournament_match_row(match, predictions.get(match.id)) for match in matches],
    )


@router.get("/teams/{team_id}/model-results", response_model=TeamModelResultsResponse)
def get_team_model_results(team_id: str, db: Session = Depends(get_db)) -> TeamModelResultsResponse:
    team = load_team_or_404(db, team_id)
    return team_model_results_payload(db, team)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def team_ref(team: Team) -> TeamRef:
    return TeamRef(id=team.id, slug=team.slug, name=team.canonical_name)


def load_team_or_404(db: Session, team_id: str) -> Team:
    team = db.scalars(
        select(Team).where(or_(Team.id == team_id, Team.slug == team_id))
    ).first()
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found")
    return team


def team_matches(db: Session, team_id: str) -> list[Match]:
    return db.scalars(
        select(Match)
        .where(or_(Match.home_team_id == team_id, Match.away_team_id == team_id))
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()


def team_predictions(db: Session, team_id: str) -> list[MatchPrediction]:
    matches = team_matches(db, team_id)
    return list(latest_predictions_by_match(db, matches).values())


def team_list_row(db: Session, team: Team) -> TeamListRow:
    matches = team_matches(db, team.id)
    predictions = list(latest_predictions_by_match(db, matches).values())
    return TeamListRow(
        team=team_ref(team),
        country_code=team.country_code,
        team_type=team.team_type,
        matches_total=len(matches),
        upcoming_matches=sum(1 for match in matches if match.status == "scheduled"),
        completed_matches=sum(1 for match in matches if match.status == "final"),
        predictions_count=len(predictions),
        data_warnings=team_data_warnings(matches, predictions),
    )


def team_data_warnings(matches: list[Match], predictions: list[MatchPrediction]) -> list[DataQualityWarning]:
    warnings: list[DataQualityWarning] = []
    scheduled = [match for match in matches if match.status == "scheduled"]
    predicted_match_ids = {prediction.match_id for prediction in predictions}
    if any(match.id not in predicted_match_ids for match in scheduled):
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="missing_predictions",
                message="One or more scheduled team matches do not have a stored prediction snapshot.",
            )
        )
    if not matches:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="no_team_matches",
                message="No normalized matches are available for this team.",
            )
        )
    return warnings


def team_rating_rows(db: Session, team: Team) -> list[TeamRatingRow]:
    persisted = db.scalars(
        select(TeamRating)
        .where(TeamRating.team_id == team.id)
        .order_by(TeamRating.as_of_date.desc(), TeamRating.id.asc())
    ).all()
    if persisted:
        return [
            TeamRatingRow(
                rating_type=rating.rating_type,
                rating_value=rating.rating_value,
                as_of_date=rating.as_of_date,
                source=rating.source,
                model_version=rating.model_version,
                uncertainty=rating.uncertainty,
            )
            for rating in persisted
        ]

    component = latest_elo_component(db, team.id)
    if component is not None:
        details = component.details_json
        value = (
            float(details["elo_home"])
            if component.match_prediction.match.home_team_id == team.id
            else float(details["elo_away"])
        )
        return [
            TeamRatingRow(
                rating_type="elo",
                rating_value=value,
                as_of_date=component.match_prediction.predicted_at,
                source="prediction_component",
                model_version=component.match_prediction.model_version,
                uncertainty=None,
            )
        ]
    return [
        TeamRatingRow(
            rating_type="elo",
            rating_value=1500.0,
            as_of_date=now_utc(),
            source="default",
            model_version=None,
            uncertainty=None,
        )
    ]


def latest_elo_component(db: Session, team_id: str) -> Optional[PredictionComponent]:
    return db.scalars(
        select(PredictionComponent)
        .join(MatchPrediction, PredictionComponent.match_prediction_id == MatchPrediction.id)
        .join(Match, MatchPrediction.match_id == Match.id)
        .where(
            PredictionComponent.component_name == "elo",
            or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
        )
        .order_by(MatchPrediction.predicted_at.desc(), PredictionComponent.id.asc())
    ).first()


def latest_team_feature_snapshot(db: Session, team_id: str) -> Optional[MatchFeatureSnapshot]:
    return db.scalars(
        select(MatchFeatureSnapshot)
        .join(Match, MatchFeatureSnapshot.match_id == Match.id)
        .where(or_(Match.home_team_id == team_id, Match.away_team_id == team_id))
        .order_by(MatchFeatureSnapshot.prediction_time_utc.desc(), MatchFeatureSnapshot.id.desc())
    ).first()


def latest_team_chemistry_summary(
    snapshot: Optional[MatchFeatureSnapshot],
    team_id: str,
) -> dict[str, object]:
    if snapshot is None:
        return {"overall": 0.0, "certainty": 0.0, "source": "unavailable"}
    side = "home" if snapshot.match.home_team_id == team_id else "away"
    chemistry = snapshot.features_jsonb.get("chemistry", {})
    payload = chemistry.get(side, {}) if isinstance(chemistry, dict) else {}
    return {
        "overall": float(payload.get("lineup_chemistry", 0.0)),
        "defense": float(payload.get("defensive_chemistry", 0.0)),
        "midfield": float(payload.get("midfield_chemistry", 0.0)),
        "attack": float(payload.get("attacking_chemistry", 0.0)),
        "central_spine": float(payload.get("central_spine_continuity", 0.0)),
        "certainty": float(payload.get("certainty", 0.0)),
        "source": snapshot.chemistry_feature_version,
    }


def latest_team_lineup_summary(
    snapshot: Optional[MatchFeatureSnapshot],
    team_id: str,
) -> dict[str, object]:
    if snapshot is None or snapshot.match_prediction.lineup_snapshot is None:
        return {"stability": 0.0, "expected_xi_value": 0.0, "rotation_risk": 1.0}
    lineup = snapshot.match_prediction.lineup_snapshot
    if snapshot.match.home_team_id == team_id:
        certainty = lineup.lineup_certainty_home
        value = lineup.expected_xi_value_home
    else:
        certainty = lineup.lineup_certainty_away
        value = lineup.expected_xi_value_away
    return {
        "stability": certainty,
        "expected_xi_value": value,
        "rotation_risk": round(1.0 - certainty, 6),
    }


def team_model_results_payload(db: Session, team: Team) -> TeamModelResultsResponse:
    predictions = team_predictions(db, team.id)
    scored = [
        prediction
        for prediction in predictions
        if prediction.result_wdl is not None and prediction.log_loss is not None
    ]
    warnings: list[ModelWarning] = []
    if len(scored) < 3:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="small_team_sample",
                message="Team-specific model results are directional until more predictions are scored.",
                metric_name="scored_predictions",
                metric_value=float(len(scored)),
            )
        )
    return TeamModelResultsResponse(
        generated_at=now_utc(),
        team=team_ref(team),
        matches_predicted=len(predictions),
        scored_predictions=len(scored),
        log_loss=mean([prediction.log_loss for prediction in scored]) if scored else None,  # type: ignore[arg-type]
        brier_score=mean([prediction.brier_score for prediction in scored if prediction.brier_score is not None])
        if any(prediction.brier_score is not None for prediction in scored)
        else None,
        calibration_note=(
            "Team sample is too small for a stable calibration note."
            if len(scored) < 20
            else "Team calibration sample is available."
        ),
        warnings=warnings,
    )
