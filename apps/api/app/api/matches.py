from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.db import get_db
from app.features.lineups import build_match_lineup_snapshot
from app.models import (
    Competition,
    LineupFeatureSnapshot,
    Match,
    MatchFeatureSnapshot,
    MatchPrediction,
    Season,
    Team,
)
from app.schemas import (
    CompetitionRef,
    DataQualityWarning,
    LineupStarterView,
    MatchChemistryView,
    MatchDetail,
    MatchFeatureResponse,
    MatchListResponse,
    MatchLineupView,
    MatchPostmortemResponse,
    MatchPredictionHistoryResponse,
    MatchPredictionDetail,
    MatchupView,
    PairChemistryView,
    PredictionMovementSummary,
    PredictionSnapshotSummary,
    ScorelineMatrixView,
    ScorelineProbability,
    PostMatchPredictionScore,
    PredictionComponentDetail,
    MatchResult,
    MatchRow,
    NeutralSite,
    PlayerImpactView,
    ProbabilityTripletView,
    TeamChemistryView,
    TeamRef,
    TeamLineupView,
)

router = APIRouter(tags=["matches"])

SORT_FIELDS = {
    "kickoff_at": "kickoff_at",
    "competition": "competition",
    "stage": "stage",
    "round": "round",
    "home_team": "home_team",
    "away_team": "away_team",
    "status": "status",
    "target_wdl": "target_wdl",
    "neutral_site": "neutral_site",
}

PROBABILITY_LABELS = {
    "H": "home",
    "D": "draw",
    "A": "away",
}


def _row_view_model(match: Match, competition: Competition, home: Team, away: Team) -> MatchRow:
    return MatchRow(
        match_id=match.id,
        kickoff_at=match.kickoff_at,
        competition=CompetitionRef(
            id=competition.id,
            slug=competition.slug,
            name=competition.name,
        ),
        stage=match.stage,
        round=match.round,
        home_team=TeamRef(id=home.id, slug=home.slug, name=home.canonical_name),
        away_team=TeamRef(id=away.id, slug=away.slug, name=away.canonical_name),
        status=match.status,
        result=MatchResult(
            home_score_ft=match.home_score_ft,
            away_score_ft=match.away_score_ft,
            target_wdl=match.target_wdl,
        ),
        neutral_site=NeutralSite(
            is_neutral_site=match.is_neutral_site,
            venue_type=match.venue_type,
            venue_name=match.venue_name,
            venue_city=match.venue_city,
            venue_country_code=match.venue_country_code,
        ),
    )


def _empty_team_lineup(team_id: str) -> TeamLineupView:
    return TeamLineupView(
        team_id=team_id,
        status="unavailable",
        formation=None,
        lineup_certainty=0.0,
        expected_xi_value=0.0,
        expected_missing_value=0,
        position_values={"attack": 0.0, "midfield": 0.0, "defense": 0.0, "gk": 0.0},
        warnings=[],
        starters=[],
    )


def _empty_lineup_view(match: Match) -> MatchLineupView:
    warning = DataQualityWarning(
        severity="info",
        code="lineup_snapshot_missing",
        message="No Stage 4 lineup snapshot is stored for this match yet.",
    )
    return MatchLineupView(
        status="unavailable",
        home=_empty_team_lineup(match.home_team_id),
        away=_empty_team_lineup(match.away_team_id),
        features={
            "expected_xi_value_home": 0.0,
            "expected_xi_value_away": 0.0,
            "xi_value_diff": 0.0,
            "attack_value_vs_defense_diff": 0.0,
            "midfield_value_diff": 0.0,
            "gk_value_diff": 0.0,
            "expected_missing_value_home": 0.0,
            "expected_missing_value_away": 0.0,
            "lineup_certainty_home": 0.0,
            "lineup_certainty_away": 0.0,
            "lineup_certainty_diff": 0.0,
        },
        warnings=[warning],
        player_impacts=[],
    )


def _lineup_status(home_status: str, away_status: str) -> str:
    if home_status == "confirmed" and away_status == "confirmed":
        return "confirmed"
    if home_status == "unavailable" and away_status == "unavailable":
        return "unavailable"
    return "expected"


def _warning_view(payload: dict[str, object]) -> DataQualityWarning:
    return DataQualityWarning(
        severity=str(payload.get("severity") or "warning"),
        code=str(payload["code"]),
        message=str(payload["message"]),
        team_id=payload.get("team_id") and str(payload["team_id"]),
        player_id=payload.get("player_id") and str(payload["player_id"]),
    )


def _pair_link_view(payload: dict[str, object]) -> PairChemistryView:
    return PairChemistryView(
        player_ids=[str(player_id) for player_id in payload.get("player_ids", [])],  # type: ignore[arg-type]
        edge=[str(position) for position in payload.get("edge", [])],  # type: ignore[arg-type]
        score=float(payload.get("score") or 0.0),
        certainty=float(payload.get("certainty") or 0.0),
        minutes_together=int(payload.get("minutes_together") or 0),
        co_starts=int(payload.get("co_starts") or 0),
        shared_matches=int(payload.get("shared_matches") or 0),
        side=str(payload.get("side") or "central"),
    )


def _team_chemistry_view(payload: dict[str, object]) -> TeamChemistryView:
    return TeamChemistryView(
        team_id=str(payload["team_id"]),
        summary={
            key: float(value)
            for key, value in payload.items()
            if key
            in {
                "lineup_chemistry",
                "defensive_chemistry",
                "midfield_chemistry",
                "attacking_chemistry",
                "left_side_chemistry",
                "right_side_chemistry",
                "central_spine_continuity",
                "formation_stability",
                "certainty",
            }
        },
        pair_links=[
            _pair_link_view(pair) for pair in payload.get("pair_links", [])  # type: ignore[arg-type]
        ],
        warnings=[_warning_view(warning) for warning in payload.get("warnings", [])],  # type: ignore[arg-type]
    )


def _team_lineup_view(payload: dict[str, object], *, fallback_team_id: str) -> TeamLineupView:
    return TeamLineupView(
        team_id=str(payload.get("team_id") or fallback_team_id),
        status=payload.get("status", "unavailable"),  # type: ignore[arg-type]
        formation=payload.get("formation") and str(payload["formation"]),
        lineup_certainty=float(payload.get("lineup_certainty") or 0.0),
        expected_xi_value=float(payload.get("expected_xi_value") or 0.0),
        expected_missing_value=int(payload.get("expected_missing_value") or 0),
        position_values={
            "attack": float((payload.get("position_values") or {}).get("attack", 0.0)),  # type: ignore[union-attr]
            "midfield": float((payload.get("position_values") or {}).get("midfield", 0.0)),  # type: ignore[union-attr]
            "defense": float((payload.get("position_values") or {}).get("defense", 0.0)),  # type: ignore[union-attr]
            "gk": float((payload.get("position_values") or {}).get("gk", 0.0)),  # type: ignore[union-attr]
        },
        warnings=[_warning_view(warning) for warning in payload.get("warnings", [])],  # type: ignore[arg-type]
        starters=[
            LineupStarterView(
                player_id=str(starter["player_id"]),
                player_name=str(starter["player_name"]),
                team_id=str(starter["team_id"]),
                primary_position=starter.get("primary_position") and str(starter["primary_position"]),
                position_group=str(starter["position_group"]),
                assigned_position=str(starter["assigned_position"]),
                start_score=float(starter["start_score"]),
                started_last_match=float(starter["started_last_match"]),
                starts_last_5=int(starter["starts_last_5"]),
                minutes_last_5=int(starter["minutes_last_5"]),
                season_minutes_share=float(starter["season_minutes_share"]),
                recent_minutes_missing=bool(starter["recent_minutes_missing"]),
                market_value=(
                    float(starter["market_value"]) if starter.get("market_value") is not None else None
                ),
                market_value_currency=starter.get("market_value_currency")
                and str(starter["market_value_currency"]),
                market_value_as_of=starter.get("market_value_as_of")
                and str(starter["market_value_as_of"]),
                market_value_missing=bool(starter["market_value_missing"]),
            )
            for starter in payload.get("starters", [])  # type: ignore[union-attr]
        ],
    )


def _lineup_view_from_payload(match: Match, payload: dict[str, object]) -> MatchLineupView:
    home = _team_lineup_view(payload.get("home", {}), fallback_team_id=match.home_team_id)  # type: ignore[arg-type]
    away = _team_lineup_view(payload.get("away", {}), fallback_team_id=match.away_team_id)  # type: ignore[arg-type]
    return MatchLineupView(
        status=_lineup_status(home.status, away.status),  # type: ignore[arg-type]
        home=home,
        away=away,
        features={key: float(value) for key, value in payload.get("features", {}).items()},  # type: ignore[union-attr]
        warnings=[_warning_view(warning) for warning in payload.get("warnings", [])],  # type: ignore[arg-type]
        player_impacts=[
            PlayerImpactView(
                player_id=str(impact["player_id"]),
                player_name=str(impact["player_name"]),
                team_id=str(impact["team_id"]),
                side=impact["side"],  # type: ignore[arg-type]
                position_group=str(impact["position_group"]),
                market_value=float(impact["market_value"]),
                market_value_currency=impact.get("market_value_currency")
                and str(impact["market_value_currency"]),
                start_score=float(impact["start_score"]),
                xi_value_share=float(impact["xi_value_share"]),
                impact_label=str(impact["impact_label"]),
            )
            for impact in payload.get("player_impacts", [])  # type: ignore[union-attr]
        ],
    )


def _lineup_view_model(match: Match, snapshot: LineupFeatureSnapshot | None) -> MatchLineupView:
    if snapshot is None:
        return _empty_lineup_view(match)
    return _lineup_view_from_payload(match, snapshot.features_json)


def _confirmed_lineup_view_model(db: Session, match: Match) -> MatchLineupView | None:
    snapshot = build_match_lineup_snapshot(
        db,
        match=match,
        match_prediction_id="live_confirmed_lineup_view",
        prediction_time_utc=datetime.now(timezone.utc),
    )
    if snapshot.home.status != "confirmed" and snapshot.away.status != "confirmed":
        return None
    return _lineup_view_from_payload(match, snapshot.to_feature_json())


def _lineup_view_for_match(db: Session, match: Match) -> MatchLineupView:
    confirmed = _confirmed_lineup_view_model(db, match)
    if confirmed is not None:
        return confirmed
    return _lineup_view_model(match, latest_lineup_snapshot(db, match_id=match.id))


def latest_lineup_snapshot(db: Session, *, match_id: str) -> LineupFeatureSnapshot | None:
    return db.scalars(
        select(LineupFeatureSnapshot)
        .where(LineupFeatureSnapshot.match_id == match_id)
        .order_by(
            LineupFeatureSnapshot.prediction_time_utc.desc(),
            LineupFeatureSnapshot.id.desc(),
        )
    ).first()


def latest_match_feature_snapshot(db: Session, *, match_id: str) -> MatchFeatureSnapshot | None:
    return db.scalars(
        select(MatchFeatureSnapshot)
        .where(MatchFeatureSnapshot.match_id == match_id)
        .order_by(
            MatchFeatureSnapshot.prediction_time_utc.desc(),
            MatchFeatureSnapshot.id.desc(),
        )
    ).first()


def _empty_chemistry_view() -> MatchChemistryView:
    return MatchChemistryView(
        status="unavailable",
        feature_version="unavailable",
        home=None,
        away=None,
        features={
            "lineup_chemistry_home": 0.0,
            "lineup_chemistry_away": 0.0,
            "lineup_chemistry_diff": 0.0,
            "defensive_chemistry_diff": 0.0,
            "midfield_chemistry_diff": 0.0,
            "attacking_chemistry_diff": 0.0,
            "left_side_chemistry_diff": 0.0,
            "right_side_chemistry_diff": 0.0,
            "central_spine_continuity_diff": 0.0,
            "formation_stability_diff": 0.0,
        },
        warnings=[
            DataQualityWarning(
                severity="info",
                code="match_features_missing",
                message="No Stage 5 chemistry snapshot is stored for this match yet.",
            )
        ],
    )


def _empty_matchup_view() -> MatchupView:
    return MatchupView(
        status="unavailable",
        feature_version="unavailable",
        features={
            "left_side_matchup": 0.0,
            "right_side_matchup": 0.0,
            "central_matchup": 0.0,
            "aerial_matchup": 0.0,
            "set_piece_matchup": 0.0,
            "transition_matchup": 0.0,
            "zone_matchup_diff": 0.0,
            "style_matchup_diff": 0.0,
            "chemistry_matchup_diff": 0.0,
            "attack_vs_defense_value_diff": 0.0,
            "midfield_control_diff": 0.0,
            "gk_shot_stopping_diff": 0.0,
        },
        explanations={},
        warnings=[
            DataQualityWarning(
                severity="info",
                code="match_features_missing",
                message="No Stage 5 matchup snapshot is stored for this match yet.",
            )
        ],
    )


def _chemistry_view_model(snapshot: MatchFeatureSnapshot | None) -> MatchChemistryView:
    if snapshot is None:
        return _empty_chemistry_view()
    chemistry = snapshot.features_jsonb.get("chemistry", {})
    if not isinstance(chemistry, dict):
        return _empty_chemistry_view()
    home = chemistry.get("home")
    away = chemistry.get("away")
    return MatchChemistryView(
        status="available",
        feature_version=str(chemistry.get("feature_version") or snapshot.chemistry_feature_version),
        home=_team_chemistry_view(home) if isinstance(home, dict) else None,
        away=_team_chemistry_view(away) if isinstance(away, dict) else None,
        features={
            key: float(value)
            for key, value in chemistry.get("features", {}).items()  # type: ignore[union-attr]
        },
        warnings=[_warning_view(warning) for warning in chemistry.get("warnings", [])],  # type: ignore[arg-type]
    )


def _matchup_view_model(snapshot: MatchFeatureSnapshot | None) -> MatchupView:
    if snapshot is None:
        return _empty_matchup_view()
    matchups = snapshot.features_jsonb.get("matchups", {})
    if not isinstance(matchups, dict):
        return _empty_matchup_view()
    return MatchupView(
        status="available",
        feature_version=str(matchups.get("feature_version") or snapshot.matchup_feature_version),
        features={
            key: float(value)
            for key, value in matchups.get("features", {}).items()  # type: ignore[union-attr]
        },
        explanations={
            str(section): {str(key): float(value) for key, value in values.items()}
            for section, values in matchups.get("explanations", {}).items()  # type: ignore[union-attr]
            if isinstance(values, dict)
        },
        warnings=[_warning_view(warning) for warning in matchups.get("warnings", [])],  # type: ignore[arg-type]
    )


def _apply_filters(
    statement: Select[tuple[Match, Competition, Team, Team]],
    *,
    competition_alias: type[Competition],
    home_alias: type[Team],
    away_alias: type[Team],
    competition: Optional[str],
    team: Optional[str],
    status: Optional[str],
    date_from: Optional[datetime],
    date_to: Optional[datetime],
    target_wdl: Optional[str],
) -> Select[tuple[Match, Competition, Team, Team]]:
    if competition:
        statement = statement.where(
            or_(
                competition_alias.id == competition,
                competition_alias.slug == competition,
                competition_alias.name.ilike(f"%{competition}%"),
            )
        )

    if team:
        team_filter = f"%{team}%"
        statement = statement.where(
            or_(
                home_alias.id == team,
                away_alias.id == team,
                home_alias.slug == team,
                away_alias.slug == team,
                home_alias.canonical_name.ilike(team_filter),
                away_alias.canonical_name.ilike(team_filter),
            )
        )

    if status:
        statement = statement.where(Match.status == status)
    if date_from:
        statement = statement.where(Match.kickoff_at >= date_from)
    if date_to:
        statement = statement.where(Match.kickoff_at <= date_to)
    if target_wdl:
        if target_wdl.lower() == "null":
            statement = statement.where(Match.target_wdl.is_(None))
        else:
            statement = statement.where(Match.target_wdl == target_wdl.upper())

    return statement


def _apply_sorting(
    statement: Select[tuple[Match, Competition, Team, Team]],
    *,
    sort: str,
    direction: Literal["asc", "desc"],
    competition_alias: type[Competition],
    home_alias: type[Team],
    away_alias: type[Team],
) -> Select[tuple[Match, Competition, Team, Team]]:
    sort_columns = {
        "kickoff_at": Match.kickoff_at,
        "competition": competition_alias.name,
        "stage": Match.stage,
        "round": Match.round,
        "home_team": home_alias.canonical_name,
        "away_team": away_alias.canonical_name,
        "status": Match.status,
        "target_wdl": Match.target_wdl,
        "neutral_site": Match.is_neutral_site,
    }
    column = sort_columns[sort]
    ordered_column = column.desc() if direction == "desc" else column.asc()
    return statement.order_by(ordered_column, Match.kickoff_at.asc(), Match.id.asc())


@router.get("/matches", response_model=MatchListResponse)
def list_matches(
    db: Session = Depends(get_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    sort: str = Query("kickoff_at"),
    direction: Literal["asc", "desc"] = Query("asc"),
    competition: Optional[str] = None,
    team: Optional[str] = None,
    status: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    target_wdl: Optional[str] = None,
) -> MatchListResponse:
    if sort not in SORT_FIELDS:
        raise HTTPException(status_code=422, detail=f"Unsupported sort field: {sort}")

    home = aliased(Team)
    away = aliased(Team)
    statement = (
        select(Match, Competition, home, away)
        .join(Competition, Match.competition_id == Competition.id)
        .join(home, Match.home_team_id == home.id)
        .join(away, Match.away_team_id == away.id)
    )
    statement = _apply_filters(
        statement,
        competition_alias=Competition,
        home_alias=home,
        away_alias=away,
        competition=competition,
        team=team,
        status=status,
        date_from=date_from,
        date_to=date_to,
        target_wdl=target_wdl,
    )

    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    statement = _apply_sorting(
        statement,
        sort=sort,
        direction=direction,
        competition_alias=Competition,
        home_alias=home,
        away_alias=away,
    )
    rows = db.execute(statement.offset((page - 1) * page_size).limit(page_size)).all()
    items = [_row_view_model(match, comp, home_team, away_team) for match, comp, home_team, away_team in rows]

    return MatchListResponse(
        page=page,
        page_size=page_size,
        total=total,
        total_pages=max(1, ceil(total / page_size)),
        items=items,
    )


@router.get("/matches/{match_id}", response_model=MatchDetail)
def get_match(match_id: str, db: Session = Depends(get_db)) -> MatchDetail:
    home = aliased(Team)
    away = aliased(Team)
    row = db.execute(
        select(Match, Competition, Season, home, away)
        .join(Competition, Match.competition_id == Competition.id)
        .join(Season, Match.season_id == Season.id)
        .join(home, Match.home_team_id == home.id)
        .join(away, Match.away_team_id == away.id)
        .where(Match.id == match_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Match not found")

    match, competition, season, home_team, away_team = row
    base = _row_view_model(match, competition, home_team, away_team)
    match_features = latest_match_feature_snapshot(db, match_id=match.id)
    return MatchDetail(
        **base.model_dump(),
        season=season.name,
        lineup=_lineup_view_for_match(db, match),
        chemistry=_chemistry_view_model(match_features),
        matchups=_matchup_view_model(match_features),
    )


def load_match_or_404(db: Session, match_id: str) -> Match:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")
    return match


def latest_prediction(db: Session, *, match_id: str) -> MatchPrediction | None:
    return db.scalars(
        select(MatchPrediction)
        .where(
            MatchPrediction.match_id == match_id,
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.desc())
    ).first()


def prediction_history(db: Session, *, match_id: str) -> list[MatchPrediction]:
    return db.scalars(
        select(MatchPrediction)
        .where(
            MatchPrediction.match_id == match_id,
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.desc())
    ).all()


def probability_values(prediction: MatchPrediction) -> dict[str, float]:
    return {
        "H": prediction.p_home,
        "D": prediction.p_draw,
        "A": prediction.p_away,
    }


def top_probability_class(prediction: MatchPrediction) -> str:
    values = probability_values(prediction)
    return max(values, key=values.get)


def snapshot_summary(prediction: MatchPrediction) -> PredictionSnapshotSummary:
    return PredictionSnapshotSummary(
        prediction_id=prediction.id,
        prediction_run_id=prediction.prediction_run_id,
        predicted_at=prediction.predicted_at,
        model_version=prediction.model_version,
        feature_version=prediction.feature_version,
        calibration_version=prediction.calibration_version,
        probabilities=ProbabilityTripletView(
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
        ),
        predicted_class=prediction.predicted_class,  # type: ignore[arg-type]
        confidence=prediction.confidence,  # type: ignore[arg-type]
        status=prediction.status,
    )


def prediction_movement_summary(
    *,
    current: MatchPrediction,
    previous: MatchPrediction,
) -> PredictionMovementSummary:
    deltas = {
        "H": current.p_home - previous.p_home,
        "D": current.p_draw - previous.p_draw,
        "A": current.p_away - previous.p_away,
    }
    largest_delta_class = max(deltas, key=lambda outcome: abs(deltas[outcome]))
    changed_predicted_class = current.predicted_class != previous.predicted_class
    drivers = movement_drivers(
        current=current,
        previous=previous,
        deltas=deltas,
        largest_delta_class=largest_delta_class,
        changed_predicted_class=changed_predicted_class,
    )
    magnitude = abs(deltas[largest_delta_class])
    review_label = "Prediction moved" if magnitude >= 0.01 else "Prediction stable"
    direction = "up" if deltas[largest_delta_class] > 0 else "down"
    return PredictionMovementSummary(
        previous_prediction_id=previous.id,
        current_prediction_id=current.id,
        delta_home=round(deltas["H"], 6),
        delta_draw=round(deltas["D"], 6),
        delta_away=round(deltas["A"], 6),
        largest_delta_class=largest_delta_class,  # type: ignore[arg-type]
        changed_predicted_class=changed_predicted_class,
        review_label=review_label,
        review_reason=(
            f"{PROBABILITY_LABELS[largest_delta_class].title()} probability moved "
            f"{direction} {magnitude:.1%} since the previous snapshot."
        ),
        drivers=drivers,
    )


def movement_drivers(
    *,
    current: MatchPrediction,
    previous: MatchPrediction,
    deltas: dict[str, float],
    largest_delta_class: str,
    changed_predicted_class: bool,
) -> list[str]:
    drivers: list[str] = []
    if changed_predicted_class:
        drivers.append(
            f"Predicted class changed from {previous.predicted_class} to {current.predicted_class}."
        )
    drivers.append(
        f"Largest probability movement is {PROBABILITY_LABELS[largest_delta_class]} "
        f"({deltas[largest_delta_class]:+.1%})."
    )
    if current.calibration_version != previous.calibration_version:
        drivers.append(
            "Calibration version changed from "
            f"{previous.calibration_version} to {current.calibration_version}."
        )
    component_driver = largest_component_driver(current=current, previous=previous)
    if component_driver is not None:
        drivers.append(component_driver)
    if current.confidence != previous.confidence:
        drivers.append(f"Confidence changed from {previous.confidence} to {current.confidence}.")
    return drivers


def largest_component_driver(
    *,
    current: MatchPrediction,
    previous: MatchPrediction,
) -> str | None:
    previous_components = {component.component_name: component for component in previous.components}
    candidates: list[tuple[float, str]] = []
    for component in current.components:
        previous_component = previous_components.get(component.component_name)
        if previous_component is None:
            continue
        component_deltas = {
            "home": component.p_home - previous_component.p_home,
            "draw": component.p_draw - previous_component.p_draw,
            "away": component.p_away - previous_component.p_away,
        }
        outcome, delta = max(component_deltas.items(), key=lambda item: abs(item[1]))
        candidates.append((abs(delta), f"{component.component_name.replace('_', ' ')} moved {outcome} {delta:+.1%}."))
    if not candidates:
        return None
    magnitude, message = max(candidates, key=lambda item: item[0])
    if magnitude < 0.005:
        return None
    return message


def prediction_component_views(prediction: MatchPrediction) -> list[PredictionComponentDetail]:
    return [
        PredictionComponentDetail(
            id=component.id,
            component_name=component.component_name,
            p_home=component.p_home,
            p_draw=component.p_draw,
            p_away=component.p_away,
            weight=component.weight,
            impact_home=component.impact_home,
            impact_draw=component.impact_draw,
            impact_away=component.impact_away,
            summary=component.summary,
            details=component.details_json,
        )
        for component in prediction.components
    ]


def scoreline_view(prediction: MatchPrediction) -> ScorelineMatrixView | None:
    component = next(
        (
            candidate
            for candidate in prediction.components
            if candidate.component_name == "poisson_score_model"
        ),
        None,
    )
    if component is None:
        return None
    details = component.details_json
    matrix = details.get("score_matrix")
    top_scorelines = details.get("top_scorelines")
    if not isinstance(matrix, list) or not isinstance(top_scorelines, list):
        return None
    return ScorelineMatrixView(
        model_key="poisson_dixon_coles_only",
        max_goals=int(details.get("max_goals") or len(matrix) - 1),
        lambda_home=float(details.get("lambda_home") or 0.0),
        lambda_away=float(details.get("lambda_away") or 0.0),
        rho=float(details.get("rho") or 0.0),
        top_scorelines=[
            ScorelineProbability(
                home_goals=int(row.get("home_goals") or 0),
                away_goals=int(row.get("away_goals") or 0),
                scoreline=str(row.get("scoreline") or "0-0"),
                probability=float(row.get("probability") or 0.0),
            )
            for row in top_scorelines
            if isinstance(row, dict)
        ],
        score_matrix=[
            [float(value) for value in row]
            for row in matrix
            if isinstance(row, list)
        ],
    )


@router.get("/matches/{match_id}/features", response_model=MatchFeatureResponse)
def get_match_features(match_id: str, db: Session = Depends(get_db)) -> MatchFeatureResponse:
    match = load_match_or_404(db, match_id)
    prediction = latest_prediction(db, match_id=match.id)
    lineup_snapshot = latest_lineup_snapshot(db, match_id=match.id)
    match_features = latest_match_feature_snapshot(db, match_id=match.id)
    warnings: list[DataQualityWarning] = []

    if prediction is None:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="prediction_missing",
                message="No stored prediction snapshot exists for this match.",
            )
        )
    if lineup_snapshot is None:
        warnings.append(
            DataQualityWarning(
                severity="info",
                code="lineup_snapshot_missing",
                message="No lineup feature snapshot exists for this match.",
            )
        )
    if match_features is None:
        warnings.append(
            DataQualityWarning(
                severity="info",
                code="match_features_missing",
                message="No chemistry/matchup feature snapshot exists for this match.",
            )
        )

    lineup_payload = lineup_snapshot.features_json if lineup_snapshot is not None else {}
    chemistry_payload = (
        match_features.features_jsonb.get("chemistry", {}) if match_features is not None else {}
    )
    matchup_payload = (
        match_features.features_jsonb.get("matchups", {}) if match_features is not None else {}
    )
    return MatchFeatureResponse(
        match_id=match.id,
        prediction_id=prediction.id if prediction is not None else None,
        prediction_time_utc=(
            match_features.prediction_time_utc
            if match_features is not None
            else lineup_snapshot.prediction_time_utc
            if lineup_snapshot is not None
            else None
        ),
        feature_versions={
            "feature_version": match_features.feature_version if match_features else "unavailable",
            "chemistry_feature_version": (
                match_features.chemistry_feature_version if match_features else "unavailable"
            ),
            "matchup_feature_version": (
                match_features.matchup_feature_version if match_features else "unavailable"
            ),
        },
        lineup_features={
            key: float(value)
            for key, value in (lineup_payload.get("features", {}) or {}).items()  # type: ignore[union-attr]
        },
        chemistry_features={
            key: float(value)
            for key, value in (chemistry_payload.get("features", {}) or {}).items()  # type: ignore[union-attr]
        },
        matchup_features={
            key: float(value)
            for key, value in (matchup_payload.get("features", {}) or {}).items()  # type: ignore[union-attr]
        },
        warnings=warnings,
    )


@router.get("/matches/{match_id}/lineups", response_model=MatchLineupView)
def get_match_lineups(match_id: str, db: Session = Depends(get_db)) -> MatchLineupView:
    match = load_match_or_404(db, match_id)
    return _lineup_view_for_match(db, match)


@router.get("/matches/{match_id}/components", response_model=list[PredictionComponentDetail])
def get_match_components(match_id: str, db: Session = Depends(get_db)) -> list[PredictionComponentDetail]:
    prediction = latest_prediction(db, match_id=match_id)
    if prediction is None:
        raise HTTPException(status_code=404, detail="Prediction not found")
    return prediction_component_views(prediction)


@router.get("/matches/{match_id}/prediction-history", response_model=MatchPredictionHistoryResponse)
def get_match_prediction_history(
    match_id: str,
    db: Session = Depends(get_db),
) -> MatchPredictionHistoryResponse:
    match = load_match_or_404(db, match_id)
    snapshots = prediction_history(db, match_id=match.id)
    movement = (
        prediction_movement_summary(current=snapshots[0], previous=snapshots[1])
        if len(snapshots) >= 2
        else None
    )
    return MatchPredictionHistoryResponse(
        match_id=match.id,
        snapshots=[snapshot_summary(prediction) for prediction in snapshots],
        movement=movement,
    )


@router.get("/matches/{match_id}/prediction", response_model=MatchPredictionDetail)
def get_match_prediction(match_id: str, db: Session = Depends(get_db)) -> MatchPredictionDetail:
    prediction = latest_prediction(db, match_id=match_id)
    if prediction is None:
        raise HTTPException(status_code=404, detail="Prediction not found")

    components = prediction_component_views(prediction)
    return MatchPredictionDetail(
        id=prediction.id,
        match_id=prediction.match_id,
        prediction_run_id=prediction.prediction_run_id,
        model_version=prediction.model_version,
        feature_version=prediction.feature_version,
        calibration_version=prediction.calibration_version,
        predicted_at=prediction.predicted_at,
        prediction_type=prediction.prediction_type,
        raw_p_home=prediction.raw_p_home,
        raw_p_draw=prediction.raw_p_draw,
        raw_p_away=prediction.raw_p_away,
        p_home=prediction.p_home,
        p_draw=prediction.p_draw,
        p_away=prediction.p_away,
        predicted_class=prediction.predicted_class,
        confidence=prediction.confidence,
        entropy=prediction.entropy,
        is_calibrated=prediction.is_calibrated,
        status=prediction.status,
        components=components,
        scorelines=scoreline_view(prediction),
    )


@router.get("/matches/{match_id}/postmortem", response_model=MatchPostmortemResponse)
def get_match_postmortem(match_id: str, db: Session = Depends(get_db)) -> MatchPostmortemResponse:
    match = load_match_or_404(db, match_id)
    prediction = latest_prediction(db, match_id=match.id)
    warnings: list[DataQualityWarning] = []

    if match.target_wdl is None:
        warnings.append(
            DataQualityWarning(
                severity="info",
                code="result_pending",
                message="Post-match review is unavailable until a final W-D-L result exists.",
            )
        )
    if prediction is None:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="prediction_missing",
                message="No stored prediction snapshot exists to review.",
            )
        )

    return MatchPostmortemResponse(
        match_id=match.id,
        result_wdl=match.target_wdl,  # type: ignore[arg-type]
        prediction=_postmatch_prediction_score(prediction, match.target_wdl)
        if prediction is not None
        else None,
        rating_update={
            "status": "unavailable",
            "message": "Team rating deltas are not persisted yet for this scored snapshot.",
        },
        calibration_update_status=(
            "pending_recalibration"
            if prediction is not None and prediction.status == "scored"
            else "not_scored"
        ),
        warnings=warnings,
    )


def _postmatch_prediction_score(
    prediction: MatchPrediction,
    target_wdl: str | None,
) -> PostMatchPredictionScore:
    assigned = None
    if target_wdl == "H":
        assigned = prediction.p_home
    elif target_wdl == "D":
        assigned = prediction.p_draw
    elif target_wdl == "A":
        assigned = prediction.p_away
    return PostMatchPredictionScore(
        prediction_id=prediction.id,
        prediction_run_id=prediction.prediction_run_id,
        model_version=prediction.model_version,
        calibration_version=prediction.calibration_version,
        predicted_at=prediction.predicted_at,
        probabilities=ProbabilityTripletView(
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
        ),
        predicted_class=prediction.predicted_class,  # type: ignore[arg-type]
        log_loss=prediction.log_loss,
        brier_score=prediction.brier_score,
        ranked_probability_score=prediction.ranked_probability_score,
        probability_assigned_to_actual=assigned,
    )
