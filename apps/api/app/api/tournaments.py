from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from random import Random
from statistics import mean
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased

from app.db import get_db
from app.models import Competition, Match, MatchPrediction, Season, Team
from app.schemas import (
    CompetitionRef,
    DataQualityWarning,
    MatchResult,
    ModelWarning,
    NeutralSite,
    ProbabilityTripletView,
    StandingRow,
    TeamRef,
    TournamentCalibrationRow,
    TournamentDataQualityResponse,
    TournamentDetailResponse,
    TournamentListResponse,
    TournamentMatchPredictionView,
    TournamentMatchRow,
    TournamentMatchesResponse,
    TournamentModelSummaryResponse,
    TournamentPredictionScoreRow,
    TournamentSimulationResponse,
    TournamentStageResponse,
    TournamentStageRound,
    TournamentStandingsResponse,
    TournamentSummaryRow,
    TournamentTeamPathRow,
)
from app.tournaments.rules import (
    KnockoutAssumptions,
    TeamStandingState,
    expected_group_state,
    knockout_advancement_probabilities,
    rank_group_standings,
)
from wc26.evaluation.metrics import (
    ProbabilityTriplet,
    log_loss,
    multiclass_brier_score,
)

router = APIRouter(tags=["tournaments"])

StageType = Literal["group", "knockout", "league", "mixed", "unknown"]
HealthStatus = Literal["healthy", "warning", "stale", "broken"]

KNOCKOUT_MARKERS = (
    "round of",
    "knockout",
    "quarter",
    "semi",
    "final",
    "third place",
)

HOME_WIN_SCORELINES = (
    (1, 0, 0.24),
    (2, 0, 0.20),
    (2, 1, 0.24),
    (3, 0, 0.10),
    (3, 1, 0.12),
    (3, 2, 0.05),
    (4, 1, 0.03),
    (4, 2, 0.02),
)
DRAW_SCORELINES = (
    (0, 0, 0.18),
    (1, 1, 0.50),
    (2, 2, 0.26),
    (3, 3, 0.06),
)
AWAY_WIN_SCORELINES = tuple((away, home, weight) for home, away, weight in HOME_WIN_SCORELINES)


@router.get("/tournaments", response_model=TournamentListResponse)
def list_tournaments(db: Session = Depends(get_db)) -> TournamentListResponse:
    generated_at = now_utc()
    competitions = db.scalars(select(Competition).order_by(Competition.name.asc())).all()
    return TournamentListResponse(
        generated_at=generated_at,
        tournaments=[
            build_tournament_summary(db, competition=competition)
            for competition in competitions
            if load_matches(db, competition_id=competition.id)
        ],
    )


@router.get("/tournaments/{competition_id}", response_model=TournamentDetailResponse)
def get_tournament(
    competition_id: str,
    db: Session = Depends(get_db),
) -> TournamentDetailResponse:
    competition = load_competition_or_404(db, competition_id)
    return TournamentDetailResponse(
        generated_at=now_utc(),
        summary=build_tournament_summary(db, competition=competition),
    )


@router.get("/tournaments/{competition_id}/stage", response_model=TournamentStageResponse)
def get_tournament_stage(
    competition_id: str,
    db: Session = Depends(get_db),
) -> TournamentStageResponse:
    competition = load_competition_or_404(db, competition_id)
    matches = load_matches(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, matches)
    current_match = current_context_match(matches)
    return TournamentStageResponse(
        generated_at=now_utc(),
        competition=competition_ref(competition),
        current_stage=current_match.stage if current_match else None,
        current_round=current_match.round if current_match else None,
        stage_type=stage_type_for(matches),
        rounds=round_rows(matches, latest_predictions),
        pressure_context=pressure_context(matches),
    )


@router.get("/tournaments/{competition_id}/matches", response_model=TournamentMatchesResponse)
def get_tournament_matches(
    competition_id: str,
    db: Session = Depends(get_db),
) -> TournamentMatchesResponse:
    competition = load_competition_or_404(db, competition_id)
    matches = load_matches(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, matches)
    return TournamentMatchesResponse(
        generated_at=now_utc(),
        competition=competition_ref(competition),
        matches=[
            tournament_match_row(match, latest_predictions.get(match.id))
            for match in sorted(matches, key=lambda row: (row.kickoff_at, row.id))
        ],
    )


@router.get("/tournaments/{competition_id}/standings", response_model=TournamentStandingsResponse)
def get_tournament_standings(
    competition_id: str,
    db: Session = Depends(get_db),
) -> TournamentStandingsResponse:
    competition = load_competition_or_404(db, competition_id)
    matches = load_matches(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, matches)
    standings = standings_rows(matches)
    warnings: list[DataQualityWarning] = []
    if not standings:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="standings_unavailable",
                message="No completed tournament results are available to derive standings.",
            )
        )
    return TournamentStandingsResponse(
        generated_at=now_utc(),
        competition=competition_ref(competition),
        stage_type=stage_type_for(matches),
        standings=standings,
        bracket_rounds=[
            row for row in round_rows(matches, latest_predictions) if is_knockout_label(row.stage, row.round)
        ],
        warnings=warnings,
    )


@router.get("/tournaments/{competition_id}/model-summary", response_model=TournamentModelSummaryResponse)
def get_tournament_model_summary(
    competition_id: str,
    db: Session = Depends(get_db),
) -> TournamentModelSummaryResponse:
    competition = load_competition_or_404(db, competition_id)
    matches = load_matches(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, matches)
    predictions = list(latest_predictions.values())
    snapshot_predictions = snapshot_quality_predictions(predictions)
    scored = [prediction for prediction in predictions if result_for_prediction(prediction) is not None]
    data_quality = data_quality_response(competition, matches, latest_predictions)
    calibration_rows = calibration_summary(scored)
    scored_with_loss = [
        prediction for prediction in scored if loss_for_prediction(prediction) is not None
    ]
    scored_with_brier = [
        prediction for prediction in scored if brier_for_prediction(prediction) is not None
    ]
    completed_matches = [match for match in matches if match.status == "final"]
    goals = [
        (match.home_score_ft or 0) + (match.away_score_ft or 0)
        for match in completed_matches
        if match.home_score_ft is not None and match.away_score_ft is not None
    ]
    warnings = model_summary_warnings(predictions, scored, data_quality)
    return TournamentModelSummaryResponse(
        generated_at=now_utc(),
        competition=competition_ref(competition),
        matches_predicted=len(predictions),
        upcoming_matches=count_upcoming(matches),
        completed_matches=count_completed(matches),
        log_loss=average([loss_for_prediction(prediction) for prediction in scored_with_loss]),
        multiclass_brier=average(
            [brier_for_prediction(prediction) for prediction in scored_with_brier]
        ),
        draw_calibration_error=calibration_error_for(calibration_rows, "D"),
        home_calibration_error=calibration_error_for(calibration_rows, "H"),
        away_calibration_error=calibration_error_for(calibration_rows, "A"),
        average_confidence=average(
            [max(prediction.p_home, prediction.p_draw, prediction.p_away) for prediction in predictions]
        ),
        average_goals=average(goals),
        draw_rate=rate([match.target_wdl == "D" for match in completed_matches if match.target_wdl]),
        upset_rate=rate(
            [
                prediction.predicted_class != result_for_prediction(prediction)
                for prediction in scored
                if result_for_prediction(prediction) is not None
            ]
        ),
        data_completeness=data_quality.data_completeness,
        model_versions=sorted({prediction.model_version for prediction in predictions}),
        feature_versions=sorted({prediction.feature_version for prediction in predictions}),
        calibration_versions=sorted({prediction.calibration_version for prediction in predictions}),
        calibration=calibration_rows,
        best_predictions=prediction_score_rows(scored, best=True),
        worst_predictions=prediction_score_rows(scored, best=False),
        warnings=warnings,
    )


@router.get("/tournaments/{competition_id}/data-quality", response_model=TournamentDataQualityResponse)
def get_tournament_data_quality(
    competition_id: str,
    db: Session = Depends(get_db),
) -> TournamentDataQualityResponse:
    competition = load_competition_or_404(db, competition_id)
    matches = load_matches(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, matches)
    return data_quality_response(competition, matches, latest_predictions)


@router.get("/tournaments/{competition_id}/simulation", response_model=TournamentSimulationResponse)
def get_tournament_simulation(
    competition_id: str,
    simulations: int = Query(default=1000, ge=100, le=20000),
    seed: Optional[int] = Query(default=17),
    db: Session = Depends(get_db),
) -> TournamentSimulationResponse:
    competition = load_competition_or_404(db, competition_id)
    matches = load_matches(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, matches)
    assumptions = KnockoutAssumptions()
    team_ids = sorted(
        {match.home_team_id for match in matches} | {match.away_team_id for match in matches}
    )
    teams = {
        team.id: team
        for team in db.scalars(select(Team).where(Team.id.in_(team_ids))).all()
    }
    simulation = run_tournament_monte_carlo(
        matches,
        latest_predictions,
        simulations=simulations,
        seed=seed,
        assumptions=assumptions,
    )
    warnings: list[DataQualityWarning] = []
    if not latest_predictions:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="simulation_predictions_missing",
                message="Tournament simulation is using completed standings only because predictions are unavailable.",
            )
        )
    return TournamentSimulationResponse(
        generated_at=now_utc(),
        competition=competition_ref(competition),
        simulations=simulations,
        assumptions=assumptions.to_json(),
        team_paths=[
            TournamentTeamPathRow(
                team=team_ref(teams[team_id]),
                expected_points=simulation["expected_points"].get(team_id, 0.0),
                expected_goal_difference=simulation["expected_goal_difference"].get(team_id, 0.0),
                group_rank=simulation["expected_rank"].get(team_id, len(team_ids)),
                advance_group=simulation["advance_group"].get(team_id, 0.0),
                finish_rank_distribution=simulation["rank_distribution"].get(team_id, {}),
                stage_advancement=simulation["stage_advancement"].get(team_id, {}),
                knockout_path=knockout_path_for_team(team_id, matches, latest_predictions, assumptions),
            )
            for team_id in team_ids
            if team_id in teams
        ],
        warnings=warnings,
    )


def run_tournament_monte_carlo(
    matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
    *,
    simulations: int,
    seed: int | None,
    assumptions: KnockoutAssumptions,
) -> dict[str, dict[str, object]]:
    rng = Random(seed)
    group_matches = [match for match in matches if not is_knockout_label(match.stage, match.round)]
    team_ids = sorted(
        {match.home_team_id for match in group_matches}
        | {match.away_team_id for match in group_matches}
    )
    if not team_ids:
        team_ids = sorted({match.home_team_id for match in matches} | {match.away_team_id for match in matches})
    point_totals = {team_id: 0.0 for team_id in team_ids}
    gd_totals = {team_id: 0.0 for team_id in team_ids}
    rank_counts: dict[str, dict[int, int]] = {team_id: defaultdict(int) for team_id in team_ids}
    group_advancement = {team_id: 0 for team_id in team_ids}
    knockout_counts: dict[str, dict[str, int]] = {team_id: defaultdict(int) for team_id in team_ids}

    for _ in range(simulations):
        states_by_group = initial_group_states(group_matches)
        for match in group_matches:
            group_label = group_label_for(match)
            states = states_by_group[group_label]
            home_goals, away_goals = simulated_scoreline(match, latest_predictions, rng)
            apply_simulated_result(states, match.home_team_id, match.away_team_id, home_goals, away_goals)
        ranked_by_group: dict[str, list[TeamStandingState]] = {}
        top_two_advancers: set[str] = set()
        for group_label, states in states_by_group.items():
            ranked = rank_group_standings(
                [
                    TeamStandingState(
                        team_id=team_id,
                        points=state["points"],
                        goal_difference=state["goal_difference"],
                        goals_for=state["goals_for"],
                    )
                    for team_id, state in states.items()
                ]
            )
            ranked_by_group[group_label] = ranked
            for rank, state in enumerate(ranked, start=1):
                point_totals[state.team_id] += state.points
                gd_totals[state.team_id] += state.goal_difference
                rank_counts[state.team_id][rank] += 1
                if rank <= 2:
                    top_two_advancers.add(state.team_id)
                    group_advancement[state.team_id] += 1
        group_slots = team_slots_for_ranked_groups(ranked_by_group)
        bracket_participants = simulate_knockout_paths(
            matches,
            latest_predictions,
            assumptions,
            rng,
            knockout_counts,
            group_slots=group_slots,
        )
        for team_id in bracket_participants - top_two_advancers:
            if team_id in group_advancement:
                group_advancement[team_id] += 1

    denominator = float(max(1, simulations))
    expected_rank = {
        team_id: min(rank_counts[team_id], key=lambda rank: (-rank_counts[team_id][rank], rank))
        if rank_counts[team_id]
        else len(team_ids)
        for team_id in team_ids
    }
    rank_distribution = {
        team_id: {
            str(rank): round(count / denominator, 6)
            for rank, count in sorted(rank_counts[team_id].items())
        }
        for team_id in team_ids
    }
    stage_advancement = {
        team_id: {
            "group": round(group_advancement[team_id] / denominator, 6),
            **{
                round_name: round(count / denominator, 6)
                for round_name, count in sorted(knockout_counts[team_id].items())
            },
        }
        for team_id in team_ids
    }
    return {
        "expected_points": {team_id: round(point_totals[team_id] / denominator, 6) for team_id in team_ids},
        "expected_goal_difference": {team_id: round(gd_totals[team_id] / denominator, 6) for team_id in team_ids},
        "expected_rank": expected_rank,
        "advance_group": {team_id: round(group_advancement[team_id] / denominator, 6) for team_id in team_ids},
        "rank_distribution": rank_distribution,
        "stage_advancement": stage_advancement,
    }


def simulated_scoreline(
    match: Match,
    latest_predictions: dict[str, MatchPrediction],
    rng: Random,
) -> tuple[int, int]:
    if match.status == "final" and match.home_score_ft is not None and match.away_score_ft is not None:
        return match.home_score_ft, match.away_score_ft
    prediction = latest_predictions.get(match.id)
    p_home = prediction.p_home if prediction is not None else 1.0 / 3.0
    p_draw = prediction.p_draw if prediction is not None else 1.0 / 3.0
    draw = rng.random()
    if draw < p_home:
        return weighted_scoreline(HOME_WIN_SCORELINES, rng)
    if draw < p_home + p_draw:
        return weighted_scoreline(DRAW_SCORELINES, rng)
    return weighted_scoreline(AWAY_WIN_SCORELINES, rng)


def weighted_scoreline(
    scorelines: tuple[tuple[int, int, float], ...],
    rng: Random,
) -> tuple[int, int]:
    draw = rng.random()
    cumulative = 0.0
    for home_goals, away_goals, weight in scorelines:
        cumulative += weight
        if draw <= cumulative:
            return home_goals, away_goals
    home_goals, away_goals, _ = scorelines[-1]
    return home_goals, away_goals


def apply_simulated_result(
    states: dict[str, dict[str, float]],
    home_team_id: str,
    away_team_id: str,
    home_goals: int,
    away_goals: int,
) -> None:
    states[home_team_id]["goal_difference"] += home_goals - away_goals
    states[home_team_id]["goals_for"] += home_goals
    states[away_team_id]["goal_difference"] += away_goals - home_goals
    states[away_team_id]["goals_for"] += away_goals
    if home_goals > away_goals:
        states[home_team_id]["points"] += 3
    elif home_goals == away_goals:
        states[home_team_id]["points"] += 1
        states[away_team_id]["points"] += 1
    else:
        states[away_team_id]["points"] += 3


def simulate_knockout_paths(
    matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
    assumptions: KnockoutAssumptions,
    rng: Random,
    knockout_counts: dict[str, dict[str, int]],
    *,
    group_slots: dict[str, str],
) -> set[str]:
    winners_by_number: dict[int, str] = {}
    losers_by_number: dict[int, str] = {}
    consumed_third_place_groups: set[str] = set()
    participants: set[str] = set()
    match_numbers = ordered_match_numbers(matches)
    for match in sorted(matches, key=lambda row: (row.kickoff_at, row.id)):
        if not is_knockout_label(match.stage, match.round):
            continue
        home_id = resolve_knockout_participant(
            match,
            side="home",
            group_slots=group_slots,
            winners_by_number=winners_by_number,
            losers_by_number=losers_by_number,
            consumed_third_place_groups=consumed_third_place_groups,
        )
        away_id = resolve_knockout_participant(
            match,
            side="away",
            group_slots=group_slots,
            winners_by_number=winners_by_number,
            losers_by_number=losers_by_number,
            consumed_third_place_groups=consumed_third_place_groups,
        )
        if home_id is None or away_id is None or home_id == away_id:
            continue
        participants.update({home_id, away_id})
        prediction = latest_predictions.get(match.id)
        round_name = str(match.round or match.stage or "knockout")
        winner_id = simulated_knockout_winner(
            home_id=home_id,
            away_id=away_id,
            prediction=prediction,
            assumptions=assumptions,
            rng=rng,
        )
        loser_id = away_id if winner_id == home_id else home_id
        match_number = match_numbers.get(match.id)
        if match_number is not None:
            winners_by_number[match_number] = winner_id
            losers_by_number[match_number] = loser_id
        knockout_counts[winner_id][round_name] += 1
    return participants


def initial_group_states(
    group_matches: list[Match],
) -> dict[str, dict[str, dict[str, float]]]:
    states_by_group: dict[str, dict[str, dict[str, float]]] = {}
    for match in group_matches:
        group_label = group_label_for(match)
        states = states_by_group.setdefault(group_label, {})
        for team_id in (match.home_team_id, match.away_team_id):
            states.setdefault(
                team_id,
                {"points": 0.0, "goal_difference": 0.0, "goals_for": 0.0},
            )
    return states_by_group


def group_label_for(match: Match) -> str:
    stage = str(match.stage or "").strip()
    if stage:
        return stage
    return "Group Stage"


def group_letter_for(label: str) -> str | None:
    normalized = label.strip().upper()
    if not normalized.startswith("GROUP "):
        return None
    suffix = normalized.removeprefix("GROUP ").strip()
    if len(suffix) == 1 and suffix.isalpha():
        return suffix
    return None


def team_slots_for_ranked_groups(
    ranked_by_group: dict[str, list[TeamStandingState]],
) -> dict[str, str]:
    slots: dict[str, str] = {}
    for group_label, ranked in ranked_by_group.items():
        letter = group_letter_for(group_label)
        if letter is None:
            continue
        for rank, state in enumerate(ranked[:3], start=1):
            slots[f"{rank}{letter}"] = state.team_id
    return slots


def ordered_match_numbers(matches: list[Match]) -> dict[str, int]:
    return {
        match.id: index
        for index, match in enumerate(
            sorted(matches, key=lambda row: (row.kickoff_at, row.id)),
            start=1,
        )
    }


def resolve_knockout_participant(
    match: Match,
    *,
    side: Literal["home", "away"],
    group_slots: dict[str, str],
    winners_by_number: dict[int, str],
    losers_by_number: dict[int, str],
    consumed_third_place_groups: set[str],
) -> str | None:
    team = match.home_team if side == "home" else match.away_team
    fallback_team_id = match.home_team_id if side == "home" else match.away_team_id
    token = bracket_token(team.canonical_name)
    if token.startswith("W") and token[1:].isdigit():
        return winners_by_number.get(int(token[1:]))
    if token.startswith("L") and token[1:].isdigit():
        return losers_by_number.get(int(token[1:]))
    if token in group_slots:
        return group_slots[token]
    if token.startswith("3") and "/" in token:
        return resolve_third_place_slot(
            token,
            group_slots=group_slots,
            consumed_third_place_groups=consumed_third_place_groups,
        )
    if is_placeholder_token(token):
        return None
    return fallback_team_id


def bracket_token(value: str) -> str:
    return value.strip().upper().replace(" ", "")


def is_placeholder_token(token: str) -> bool:
    if len(token) >= 2 and token[0] in {"W", "L"} and token[1:].isdigit():
        return True
    if len(token) == 2 and token[0] in {"1", "2", "3"} and token[1].isalpha():
        return True
    if token.startswith("3") and "/" in token:
        return True
    return False


def resolve_third_place_slot(
    token: str,
    *,
    group_slots: dict[str, str],
    consumed_third_place_groups: set[str],
) -> str | None:
    candidate_letters = [
        letter
        for letter in token[1:].split("/")
        if len(letter) == 1 and letter.isalpha()
    ]
    for letter in candidate_letters:
        if letter in consumed_third_place_groups:
            continue
        team_id = group_slots.get(f"3{letter}")
        if team_id is None:
            continue
        consumed_third_place_groups.add(letter)
        return team_id
    return None


def simulated_knockout_winner(
    *,
    home_id: str,
    away_id: str,
    prediction: MatchPrediction | None,
    assumptions: KnockoutAssumptions,
    rng: Random,
) -> str:
    if prediction is None:
        return home_id if rng.random() < 0.5 else away_id
    advancement = knockout_advancement_probabilities(
        p_home_90=prediction.p_home,
        p_draw_90=prediction.p_draw,
        p_away_90=prediction.p_away,
        assumptions=assumptions,
    )
    return home_id if rng.random() < advancement["home_advancement"] else away_id


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def knockout_path_for_team(
    team_id: str,
    matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
    assumptions: KnockoutAssumptions,
) -> dict[str, float]:
    path: dict[str, float] = {}
    for match in matches:
        if not is_knockout_label(match.stage, match.round):
            continue
        prediction = latest_predictions.get(match.id)
        if prediction is None:
            continue
        if match.home_team_id == team_id:
            advancement = knockout_advancement_probabilities(
                p_home_90=prediction.p_home,
                p_draw_90=prediction.p_draw,
                p_away_90=prediction.p_away,
                assumptions=assumptions,
            )
            path[str(match.round or match.stage or "knockout")] = advancement["home_advancement"]
        elif match.away_team_id == team_id:
            advancement = knockout_advancement_probabilities(
                p_home_90=prediction.p_home,
                p_draw_90=prediction.p_draw,
                p_away_90=prediction.p_away,
                assumptions=assumptions,
            )
            path[str(match.round or match.stage or "knockout")] = advancement["away_advancement"]
    return path


def competition_ref(competition: Competition) -> CompetitionRef:
    return CompetitionRef(id=competition.id, slug=competition.slug, name=competition.name)


def team_ref(team: Team) -> TeamRef:
    return TeamRef(id=team.id, slug=team.slug, name=team.canonical_name)


def load_competition_or_404(db: Session, competition_id: str) -> Competition:
    competition = db.scalars(
        select(Competition).where(
            or_(Competition.id == competition_id, Competition.slug == competition_id)
        )
    ).first()
    if competition is None:
        raise HTTPException(status_code=404, detail="Tournament not found")
    return competition


def load_matches(db: Session, *, competition_id: str) -> list[Match]:
    return db.scalars(
        select(Match)
        .where(Match.competition_id == competition_id)
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()


def latest_predictions_by_match(
    db: Session,
    matches: list[Match],
) -> dict[str, MatchPrediction]:
    match_ids = [match.id for match in matches]
    if not match_ids:
        return {}
    predictions = db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id.in_(match_ids))
        .where(MatchPrediction.prediction_type != "historical_backtest")
        .order_by(
            MatchPrediction.match_id.asc(),
            MatchPrediction.predicted_at.desc(),
            MatchPrediction.id.desc(),
        )
    ).all()
    latest: dict[str, MatchPrediction] = {}
    for prediction in predictions:
        latest.setdefault(prediction.match_id, prediction)
    return latest


def build_tournament_summary(db: Session, *, competition: Competition) -> TournamentSummaryRow:
    matches = load_matches(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, matches)
    current_match = current_context_match(matches)
    data_quality = data_quality_response(competition, matches, latest_predictions)
    season = season_name_for(matches)
    return TournamentSummaryRow(
        competition=competition_ref(competition),
        season=season,
        competition_type=competition.competition_type,
        team_type=competition.team_type,
        current_stage=current_match.stage if current_match else None,
        next_kickoff_at=next_kickoff(matches),
        matches_total=len(matches),
        upcoming_matches=count_upcoming(matches),
        completed_matches=count_completed(matches),
        matches_predicted=len(latest_predictions),
        data_health_status=data_quality.health_status,
        warnings=[
            ModelWarning(
                severity=warning_severity_for(data_quality.health_status),
                code=warning.code,
                message=warning.message,
            )
            for warning in data_quality.warnings[:3]
        ],
    )


def season_name_for(matches: list[Match]) -> Optional[str]:
    for match in matches:
        if match.season is not None:
            return match.season.name
    return None


def count_upcoming(matches: list[Match]) -> int:
    return sum(1 for match in matches if match.status == "scheduled")


def count_completed(matches: list[Match]) -> int:
    return sum(1 for match in matches if match.status == "final")


def current_context_match(matches: list[Match]) -> Match | None:
    upcoming = [match for match in matches if match.status == "scheduled"]
    if upcoming:
        return min(upcoming, key=lambda match: (match.kickoff_at, match.id))
    completed = [match for match in matches if match.status == "final"]
    if completed:
        return max(completed, key=lambda match: (match.kickoff_at, match.id))
    return matches[0] if matches else None


def next_kickoff(matches: list[Match]) -> Optional[datetime]:
    upcoming = [match.kickoff_at for match in matches if match.status == "scheduled"]
    return min(upcoming) if upcoming else None


def stage_type_for(matches: list[Match]) -> StageType:
    labels = [label.lower() for match in matches for label in (match.stage or "", match.round or "") if label]
    if not labels:
        return "unknown"
    has_group = any("group" in label for label in labels)
    has_knockout = any(any(marker in label for marker in KNOCKOUT_MARKERS) for label in labels)
    if has_group and has_knockout:
        return "mixed"
    if has_group:
        return "group"
    if has_knockout:
        return "knockout"
    if any("matchday" in label for label in labels):
        return "league"
    return "unknown"


def is_knockout_label(stage: Optional[str], round_name: Optional[str]) -> bool:
    label = " ".join(part for part in (stage, round_name) if part).lower()
    return any(marker in label for marker in KNOCKOUT_MARKERS)


def round_rows(
    matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
) -> list[TournamentStageRound]:
    grouped: dict[tuple[Optional[str], Optional[str]], list[Match]] = defaultdict(list)
    for match in matches:
        grouped[(match.stage, match.round)].append(match)
    rows = []
    for (stage, round_name), group_matches in grouped.items():
        rows.append(
            TournamentStageRound(
                stage=stage,
                round=round_name,
                scheduled=len(group_matches),
                completed=count_completed(group_matches),
                predicted=sum(1 for match in group_matches if match.id in latest_predictions),
            )
        )
    return sorted(
        rows,
        key=lambda row: min(
            match.kickoff_at
            for match in matches
            if match.stage == row.stage and match.round == row.round
        ),
    )


def pressure_context(matches: list[Match]) -> list[DataQualityWarning]:
    warnings: list[DataQualityWarning] = []
    if any(match.is_neutral_site for match in matches):
        warnings.append(
            DataQualityWarning(
                severity="info",
                code="neutral_site_context",
                message=(
                    "Neutral-site API home labels are shown as tournament context, "
                    "not normal home advantage."
                ),
            )
        )
    if stage_type_for(matches) == "group":
        warnings.append(
            DataQualityWarning(
                severity="info",
                code="standings_pressure_context",
                message="Stage pressure is derived from standings and remaining fixtures.",
            )
        )
    return warnings


def tournament_match_row(
    match: Match,
    prediction: MatchPrediction | None,
) -> TournamentMatchRow:
    return TournamentMatchRow(
        match_id=match.id,
        kickoff_at=match.kickoff_at,
        stage=match.stage,
        round=match.round,
        home_team=team_ref(match.home_team),
        away_team=team_ref(match.away_team),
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
        prediction=prediction_view(prediction),
        importance=importance_label(match),
        lineup_certainty=lineup_certainty(prediction),
        data_warnings=match_warnings(match, prediction),
    )


def prediction_view(prediction: MatchPrediction | None) -> TournamentMatchPredictionView | None:
    if prediction is None:
        return None
    return TournamentMatchPredictionView(
        prediction_id=prediction.id,
        prediction_run_id=prediction.prediction_run_id,
        model_version=prediction.model_version,
        feature_version=prediction.feature_version,
        calibration_version=prediction.calibration_version,
        predicted_at=prediction.predicted_at,
        probabilities=ProbabilityTripletView(
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
        ),
        predicted_class=prediction.predicted_class,  # type: ignore[arg-type]
        confidence=prediction.confidence,  # type: ignore[arg-type]
        status=prediction.status,
        log_loss=loss_for_prediction(prediction),
        brier_score=brier_for_prediction(prediction),
    )


def importance_label(match: Match) -> str:
    return " / ".join(part for part in (match.stage, match.round) if part) or "Tournament fixture"


def lineup_certainty(prediction: MatchPrediction | None) -> Optional[float]:
    if prediction is None or prediction.lineup_snapshot is None:
        return None
    return round(
        (
            prediction.lineup_snapshot.lineup_certainty_home
            + prediction.lineup_snapshot.lineup_certainty_away
        )
        / 2,
        6,
    )


def match_warnings(match: Match, prediction: MatchPrediction | None) -> list[DataQualityWarning]:
    warnings: list[DataQualityWarning] = []
    if prediction is None and match.status == "scheduled":
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="prediction_missing",
                message="Scheduled match does not have a stored prediction snapshot yet.",
            )
        )
    if match.is_neutral_site:
        warnings.append(
            DataQualityWarning(
                severity="info",
                code="neutral_site_context",
                message="Neutral-site home label should not be read as normal home advantage.",
            )
        )
    return warnings


def standings_rows(matches: list[Match]) -> list[StandingRow]:
    table: dict[str, dict[str, object]] = {}
    teams: dict[str, Team] = {}
    for match in matches:
        teams[match.home_team_id] = match.home_team
        teams[match.away_team_id] = match.away_team
        for team_id in (match.home_team_id, match.away_team_id):
            table.setdefault(
                team_id,
                {
                    "played": 0,
                    "won": 0,
                    "drawn": 0,
                    "lost": 0,
                    "goals_for": 0,
                    "goals_against": 0,
                    "points": 0,
                    "form": [],
                },
            )
        if match.status != "final" or match.home_score_ft is None or match.away_score_ft is None:
            continue
        apply_standing_result(
            table[match.home_team_id],
            goals_for=match.home_score_ft,
            goals_against=match.away_score_ft,
        )
        apply_standing_result(
            table[match.away_team_id],
            goals_for=match.away_score_ft,
            goals_against=match.home_score_ft,
        )
    sorted_rows = sorted(
        table.items(),
        key=lambda item: (
            -int(item[1]["points"]),
            -(int(item[1]["goals_for"]) - int(item[1]["goals_against"])),
            -int(item[1]["goals_for"]),
            teams[item[0]].canonical_name,
        ),
    )
    return [
        StandingRow(
            rank=index,
            team=team_ref(teams[team_id]),
            played=int(values["played"]),
            won=int(values["won"]),
            drawn=int(values["drawn"]),
            lost=int(values["lost"]),
            goals_for=int(values["goals_for"]),
            goals_against=int(values["goals_against"]),
            goal_difference=int(values["goals_for"]) - int(values["goals_against"]),
            points=int(values["points"]),
            form=values["form"],  # type: ignore[arg-type]
        )
        for index, (team_id, values) in enumerate(sorted_rows, start=1)
    ]


def apply_standing_result(
    values: dict[str, object],
    *,
    goals_for: int,
    goals_against: int,
) -> None:
    values["played"] = int(values["played"]) + 1
    values["goals_for"] = int(values["goals_for"]) + goals_for
    values["goals_against"] = int(values["goals_against"]) + goals_against
    form = values["form"]
    assert isinstance(form, list)
    if goals_for > goals_against:
        values["won"] = int(values["won"]) + 1
        values["points"] = int(values["points"]) + 3
        form.append("W")
    elif goals_for == goals_against:
        values["drawn"] = int(values["drawn"]) + 1
        values["points"] = int(values["points"]) + 1
        form.append("D")
    else:
        values["lost"] = int(values["lost"]) + 1
        form.append("L")


def result_for_prediction(prediction: MatchPrediction) -> Optional[str]:
    return prediction.result_wdl or prediction.match.target_wdl


def probabilities_for(prediction: MatchPrediction) -> ProbabilityTriplet:
    return ProbabilityTriplet(prediction.p_home, prediction.p_draw, prediction.p_away)


def loss_for_prediction(prediction: MatchPrediction) -> Optional[float]:
    result = result_for_prediction(prediction)
    if result is None:
        return prediction.log_loss
    return log_loss(probabilities_for(prediction), result)  # type: ignore[arg-type]


def brier_for_prediction(prediction: MatchPrediction) -> Optional[float]:
    result = result_for_prediction(prediction)
    if result is None:
        return prediction.brier_score
    return multiclass_brier_score(probabilities_for(prediction), result)  # type: ignore[arg-type]


def calibration_summary(predictions: list[MatchPrediction]) -> list[TournamentCalibrationRow]:
    rows: list[TournamentCalibrationRow] = []
    for outcome, field_name in (("H", "p_home"), ("D", "p_draw"), ("A", "p_away")):
        values = [float(getattr(prediction, field_name)) for prediction in predictions]
        if not values:
            rows.append(
                TournamentCalibrationRow(
                    outcome_class=outcome,  # type: ignore[arg-type]
                    average_predicted=0.0,
                    observed_rate=None,
                    calibration_error=None,
                    sample_count=0,
                )
            )
            continue
        observed = [
            result_for_prediction(prediction) == outcome
            for prediction in predictions
            if result_for_prediction(prediction) is not None
        ]
        observed_rate = rate(observed)
        avg_predicted = mean(values)
        rows.append(
            TournamentCalibrationRow(
                outcome_class=outcome,  # type: ignore[arg-type]
                average_predicted=avg_predicted,
                observed_rate=observed_rate,
                calibration_error=(
                    abs(avg_predicted - observed_rate) if observed_rate is not None else None
                ),
                sample_count=len(values),
            )
        )
    return rows


def calibration_error_for(
    rows: list[TournamentCalibrationRow],
    outcome: Literal["H", "D", "A"],
) -> Optional[float]:
    row = next((candidate for candidate in rows if candidate.outcome_class == outcome), None)
    return row.calibration_error if row else None


def prediction_score_rows(
    predictions: list[MatchPrediction],
    *,
    best: bool,
    limit: int = 5,
) -> list[TournamentPredictionScoreRow]:
    sortable = [
        prediction for prediction in predictions if loss_for_prediction(prediction) is not None
    ]
    sortable.sort(
        key=lambda prediction: loss_for_prediction(prediction) or 0.0,
        reverse=not best,
    )
    return [
        TournamentPredictionScoreRow(
            prediction_id=prediction.id,
            match_id=prediction.match_id,
            home_team=prediction.match.home_team.canonical_name,
            away_team=prediction.match.away_team.canonical_name,
            predicted_class=prediction.predicted_class,  # type: ignore[arg-type]
            result_wdl=result_for_prediction(prediction),  # type: ignore[arg-type]
            probabilities=ProbabilityTripletView(
                p_home=prediction.p_home,
                p_draw=prediction.p_draw,
                p_away=prediction.p_away,
            ),
            confidence=prediction.confidence,
            log_loss=loss_for_prediction(prediction),
            brier_score=brier_for_prediction(prediction),
        )
        for prediction in sortable[:limit]
    ]


def data_quality_response(
    competition: Competition,
    matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
) -> TournamentDataQualityResponse:
    scheduled = [match for match in matches if match.status == "scheduled"]
    completed = [match for match in matches if match.status == "final"]
    predictions = list(latest_predictions.values())
    snapshot_predictions = snapshot_quality_predictions(predictions)
    scored = [prediction for prediction in predictions if result_for_prediction(prediction) is not None]
    fixture_coverage = 1.0 if matches else 0.0
    result_coverage = coverage(
        sum(1 for match in completed if match.target_wdl is not None),
        len(completed),
    )
    prediction_coverage = coverage(
        sum(1 for match in scheduled if match.id in latest_predictions),
        len(scheduled),
    )
    scored_prediction_coverage = coverage(len(scored), len(predictions))
    lineup_snapshot_coverage = coverage(
        sum(1 for prediction in snapshot_predictions if prediction.lineup_snapshot is not None),
        len(snapshot_predictions),
    )
    feature_snapshot_coverage = coverage(
        sum(1 for prediction in snapshot_predictions if prediction.match_feature_snapshot is not None),
        len(snapshot_predictions),
    )
    completeness = round(
        mean(
            [
                fixture_coverage,
                result_coverage,
                prediction_coverage,
                scored_prediction_coverage,
                lineup_snapshot_coverage,
                feature_snapshot_coverage,
            ]
        ),
        6,
    )
    warnings = data_quality_warnings(
        matches=matches,
        scheduled=scheduled,
        predictions=predictions,
        scored=scored,
        prediction_coverage=prediction_coverage,
        scored_prediction_coverage=scored_prediction_coverage,
        lineup_snapshot_coverage=lineup_snapshot_coverage,
        feature_snapshot_coverage=feature_snapshot_coverage,
    )
    return TournamentDataQualityResponse(
        generated_at=now_utc(),
        competition=competition_ref(competition),
        health_status=health_status_for(matches, completeness, warnings),
        fixture_coverage=fixture_coverage,
        result_coverage=result_coverage,
        prediction_coverage=prediction_coverage,
        scored_prediction_coverage=scored_prediction_coverage,
        lineup_snapshot_coverage=lineup_snapshot_coverage,
        feature_snapshot_coverage=feature_snapshot_coverage,
        data_completeness=completeness,
        warnings=warnings,
    )


def data_quality_warnings(
    *,
    matches: list[Match],
    scheduled: list[Match],
    predictions: list[MatchPrediction],
    scored: list[MatchPrediction],
    prediction_coverage: float,
    scored_prediction_coverage: float,
    lineup_snapshot_coverage: float,
    feature_snapshot_coverage: float,
) -> list[DataQualityWarning]:
    warnings: list[DataQualityWarning] = []
    if not matches:
        warnings.append(
            DataQualityWarning(
                severity="critical",
                code="missing_fixtures",
                message="No normalized fixtures are available for this tournament.",
            )
        )
    if scheduled and prediction_coverage < 1:
        warnings.append(
            DataQualityWarning(
                severity="warning" if prediction_coverage > 0 else "critical",
                code="missing_predictions",
                message="One or more scheduled matches do not have stored prediction snapshots.",
            )
        )
    if predictions and scored_prediction_coverage == 0:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="missing_scored_predictions",
                message="No scored tournament prediction snapshots are available yet.",
            )
        )
    if predictions and len(scored) < 3:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="small_scored_sample",
                message="Tournament model metrics are based on a small scored sample.",
            )
        )
    if predictions and lineup_snapshot_coverage < 0.8:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="lineup_snapshot_coverage_low",
                message="Lineup snapshot coverage is below the tournament quality target.",
            )
        )
    if predictions and feature_snapshot_coverage < 0.8:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="feature_snapshot_coverage_low",
                message="Feature snapshot coverage is below the tournament quality target.",
            )
        )
    return warnings


def snapshot_quality_predictions(predictions: list[MatchPrediction]) -> list[MatchPrediction]:
    return [
        prediction
        for prediction in predictions
        if prediction.prediction_type != "historical_backtest"
    ]


def model_summary_warnings(
    predictions: list[MatchPrediction],
    scored: list[MatchPrediction],
    data_quality: TournamentDataQualityResponse,
) -> list[ModelWarning]:
    warnings = [
        ModelWarning(
            severity=warning_severity_for(data_quality.health_status),
            code=warning.code,
            message=warning.message,
        )
        for warning in data_quality.warnings
    ]
    if not predictions:
        warnings.append(
            ModelWarning(
                severity="critical",
                code="no_tournament_predictions",
                message="No stored prediction snapshots are available for this tournament.",
            )
        )
    elif len(scored) < 3:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="small_tournament_sample",
                message="Tournament-specific performance is directional until more matches are scored.",
                metric_name="scored_predictions",
                metric_value=float(len(scored)),
            )
        )
    return warnings


def health_status_for(
    matches: list[Match],
    completeness: float,
    warnings: list[DataQualityWarning],
) -> HealthStatus:
    if not matches or any(warning.severity == "critical" for warning in warnings):
        return "broken"
    if completeness < 0.5:
        return "stale"
    if warnings or completeness < 0.85:
        return "warning"
    return "healthy"


def warning_severity_for(status: HealthStatus) -> Literal["info", "warning", "critical"]:
    if status == "broken":
        return "critical"
    if status in {"warning", "stale"}:
        return "warning"
    return "info"


def coverage(numerator: int, denominator: int) -> float:
    if denominator == 0:
        return 1.0
    return round(numerator / denominator, 6)


def average(values: list[float | int | None]) -> Optional[float]:
    present = [float(value) for value in values if value is not None]
    return mean(present) if present else None


def rate(values: list[bool]) -> Optional[float]:
    if not values:
        return None
    return sum(1 for value in values if value) / len(values)
