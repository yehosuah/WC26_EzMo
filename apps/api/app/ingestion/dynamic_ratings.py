from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.models import Competition, Match, TeamRating


DYNAMIC_RATING_VERSION = "dynamic_public_ratings_v0"
RATING_SOURCE = "public_dynamic_rating"
DEFAULT_RATING = 1500.0
DEFAULT_GOAL_RATE = 1.25


@dataclass(frozen=True)
class DynamicRatingSummary:
    matches_used: int
    rating_rows_written: int
    as_of: datetime


def build_dynamic_team_ratings(
    db: Session,
    *,
    as_of: datetime | None = None,
) -> DynamicRatingSummary:
    as_of = ensure_utc(as_of or datetime.now(timezone.utc))
    matches = db.scalars(
        select(Match)
        .join(Competition, Match.competition_id == Competition.id)
        .where(
            Competition.team_type == "national",
            Match.target_wdl.in_(("H", "D", "A")),
            Match.home_score_ft.is_not(None),
            Match.away_score_ft.is_not(None),
            Match.kickoff_at < as_of,
        )
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()

    overall: dict[str, float] = {}
    attack: dict[str, float] = {}
    defense: dict[str, float] = {}
    rows_written = 0
    matches_used = 0

    for match in matches:
        if match.home_score_ft is None or match.away_score_ft is None:
            continue
        if match.target_wdl not in {"H", "D", "A"}:
            continue

        kickoff = ensure_utc(match.kickoff_at)
        rating_as_of = kickoff - timedelta(minutes=1)
        importance = match_importance(match)
        for side, team_id in (("home", match.home_team_id), ("away", match.away_team_id)):
            rows_written += upsert_rating_row(
                db,
                team_id=team_id,
                match=match,
                side=side,
                as_of_date=rating_as_of,
                rating_type="dynamic_overall",
                rating_value=rating_for(overall, team_id),
                importance=importance,
            )
            rows_written += upsert_rating_row(
                db,
                team_id=team_id,
                match=match,
                side=side,
                as_of_date=rating_as_of,
                rating_type="dynamic_attack",
                rating_value=rating_for(attack, team_id),
                importance=importance,
            )
            rows_written += upsert_rating_row(
                db,
                team_id=team_id,
                match=match,
                side=side,
                as_of_date=rating_as_of,
                rating_type="dynamic_defense",
                rating_value=rating_for(defense, team_id),
                importance=importance,
            )

        update_ratings(
            overall=overall,
            attack=attack,
            defense=defense,
            match=match,
            importance=importance,
        )
        matches_used += 1

    db.commit()
    return DynamicRatingSummary(
        matches_used=matches_used,
        rating_rows_written=rows_written,
        as_of=as_of,
    )


def upsert_rating_row(
    db: Session,
    *,
    team_id: str,
    match: Match,
    side: str,
    as_of_date: datetime,
    rating_type: str,
    rating_value: float,
    importance: float,
) -> int:
    rating_id = stable_entity_id(
        "team_rating",
        team_id,
        rating_type,
        as_of_date.isoformat(),
        match.id,
        side,
        RATING_SOURCE,
        readable=team_id,
    )
    row = db.get(TeamRating, rating_id)
    created = row is None
    if row is None:
        row = TeamRating(id=rating_id, team_id=team_id)
        db.add(row)
    row.as_of_date = as_of_date
    row.rating_type = rating_type
    row.rating_value = round(rating_value, 6)
    row.uncertainty = uncertainty_for(match_count_hint=importance)
    row.source = RATING_SOURCE
    row.model_version = DYNAMIC_RATING_VERSION
    row.metadata_json = {
        "match_id": match.id,
        "side": side,
        "importance": importance,
        "stage": match.stage,
        "round": match.round,
        "leakage_guard": "rating captured before applying this match result",
    }
    return 1 if created else 0


def update_ratings(
    *,
    overall: dict[str, float],
    attack: dict[str, float],
    defense: dict[str, float],
    match: Match,
    importance: float,
) -> None:
    home_id = match.home_team_id
    away_id = match.away_team_id
    home_score = float(match.home_score_ft or 0)
    away_score = float(match.away_score_ft or 0)

    home_overall = rating_for(overall, home_id)
    away_overall = rating_for(overall, away_id)
    home_advantage = 0.0 if match.is_neutral_site else 65.0
    expected_home = 1.0 / (1.0 + 10.0 ** (-(home_overall - away_overall + home_advantage) / 400.0))
    actual_home = {"H": 1.0, "D": 0.5, "A": 0.0}[str(match.target_wdl)]
    delta = importance * (actual_home - expected_home)
    overall[home_id] = home_overall + delta
    overall[away_id] = away_overall - delta

    home_expected_goals = expected_goals(
        attacking_rating=rating_for(attack, home_id),
        defending_rating=rating_for(defense, away_id),
    )
    away_expected_goals = expected_goals(
        attacking_rating=rating_for(attack, away_id),
        defending_rating=rating_for(defense, home_id),
    )
    home_goal_delta = clamp(home_score - home_expected_goals, -3.0, 3.0)
    away_goal_delta = clamp(away_score - away_expected_goals, -3.0, 3.0)
    goal_scale = importance * 0.12

    attack[home_id] = rating_for(attack, home_id) + goal_scale * home_goal_delta
    defense[away_id] = rating_for(defense, away_id) - goal_scale * home_goal_delta
    attack[away_id] = rating_for(attack, away_id) + goal_scale * away_goal_delta
    defense[home_id] = rating_for(defense, home_id) - goal_scale * away_goal_delta


def match_importance(match: Match) -> float:
    label = f"{match.competition.name if match.competition is not None else ''} {match.stage or ''} {match.round or ''}".lower()
    if "world cup" in label:
        if any(token in label for token in ("quarter", "semi", "final", "third")):
            return 60.0
        return 50.0
    if "qual" in label:
        return 25.0
    if "nations league" in label:
        return 25.0 if any(token in label for token in ("semi", "final", "play")) else 15.0
    if any(token in label for token in ("euro", "copa", "afcon", "asian cup", "gold cup")):
        return 40.0 if any(token in label for token in ("quarter", "semi", "final")) else 35.0
    if "friendly" in label:
        return 10.0
    return 20.0


def expected_goals(*, attacking_rating: float, defending_rating: float) -> float:
    return clamp(DEFAULT_GOAL_RATE + (attacking_rating - defending_rating) / 800.0, 0.2, 3.5)


def rating_for(ratings: dict[str, float], team_id: str) -> float:
    return ratings.get(team_id, DEFAULT_RATING)


def uncertainty_for(*, match_count_hint: float) -> float:
    if not isfinite(match_count_hint) or match_count_hint <= 0:
        return 95.0
    return max(40.0, 95.0 - min(match_count_hint, 60.0) * 0.5)


def clamp(value: float, minimum: float, maximum: float) -> float:
    return min(maximum, max(minimum, value))


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
